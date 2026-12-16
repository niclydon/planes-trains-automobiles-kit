"""alert_producer.py - scanner events -> display alert cards.

The bridge between the scanner store and the sky display's
scanner-alert overlay. It polls the store's events table for
the popup-worthy kinds, groups events into incidents, and
writes the alert file the display serves - atomically, so a
reader never sees a torn file - plus an append-only JSONL
history of everything it ever emitted.

Grouping, two sources in priority order:

  1. An incident catalog, when the deployment keeps one: a
     catalog database whose thread_map(event_id -> thread_id)
     already groups events into incidents (built by whatever
     cataloguing the deployment runs). Optional: no catalog,
     no problem.
  2. Deterministic chaining, always available: same feed +
     talkgroup events whose gaps stay under CHAIN_GAP_S chain
     into one incident, capped at MAX_SPAN_S. A new kind
     joining an open chain upgrades the incident's kind by
     popup priority rather than opening a second card.

Expiry: an incident's card lives until EXPIRY_S after its
newest event; the write cycle drops expired cards. Kind
allowlists are per feed (configuration): a feed that carries
only some popup kinds says so, and everything else on that
feed stays in the store for search without ever reaching the
display.

The output contract (docs/scanner-api.md): the file is
{"updated": epoch, "alerts": [...]} and each alert carries
exactly id, kind, severity, feed, talkgroup, summary, excerpt,
at, expires. severity is "high" for every popup kind - the
POPUP_KINDS table IS the severity gate; kinds not in it never
produce cards.

Own-receiver only: the producer reads the kit scanner store,
which is fed by your own receivers (scanner/ingest.py). It has
no hosted-stream source and never will (see
scanner/__init__.py).
"""

from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys
import time

# Neutral defaults: paths live beside the deployment's data
# directory unless the caller says otherwise (the MCP server
# and the config adapter pass config-resolved paths).
DEFAULT_DB = "scanner.db"
DEFAULT_CATALOG_DB = None
DEFAULT_STATE = "alert-producer-state.json"
DEFAULT_OUT = "scanner-alerts.json"
DEFAULT_JSONL = "scanner-alerts.jsonl"
DEFAULT_CONFIG = None

# The ATC feed is the one non-public-safety feed whose events
# surface on the display (emergencies and go-arounds are sky
# events). The feed id is the deployment's own.
ATC_FEED = "atc"
CHAIN_GAP_S = 600.0    # mirrors catalog.THREAD_GAP_S
MAX_SPAN_S = 2700.0    # mirrors catalog.THREAD_MAX_SPAN_S
EXPIRY_S = 600.0       # alert lives until last matching call + 600 s

# Popup set, highest priority first. Priority decides the surviving
# kind when several kinds land on one incident.
KIND_PRIORITY = {
    "officer_down": 100,
    "shots_fired": 95,
    "working_fire": 90,
    "structure_fire": 85,
    "local_watch": 84,
    "mva_serious": 80,
    "serious_injury": 75,
    "water_rescue": 70,
    "hazmat": 65,
    "rail_incident": 60,
    "pursuit": 55,
    "medevac": 50,
    "search": 45,
    "atc_emergency": 40,
}
POPUP_KINDS = frozenset(KIND_PRIORITY)

KIND_LABELS = {
    "officer_down": "Officer down",
    "shots_fired": "Shots fired",
    "working_fire": "Working fire",
    "structure_fire": "Structure fire",
    "local_watch": "Local watch",
    "mva_serious": "Serious crash",
    "serious_injury": "Serious injury",
    "water_rescue": "Water rescue",
    "hazmat": "Hazmat incident",
    "rail_incident": "Rail incident",
    "pursuit": "Pursuit",
    "medevac": "Medevac",
    "search": "Search underway",
    "atc_emergency": "Aircraft emergency",
}


def load_feed_alert_kinds(config_path):
    """Per-feed popup allowlists from the scanner config.

    A feed entry carrying an "alert_kinds" list maps to that set of
    kinds; every other feed is absent from the result and keeps the
    default kind set. A missing or unreadable config yields no
    policies at all: the producer degrades to the default behavior
    rather than going dark.
    """
    policies = {}
    if not config_path:
        return policies
    try:
        with open(config_path, encoding="utf-8") as fh:
            config = json.load(fh)
    except (OSError, ValueError):
        return policies
    for feed in config.get("feeds", []):
        kinds = feed.get("alert_kinds")
        if isinstance(kinds, list) and kinds:
            policies[str(feed.get("id"))] = frozenset(
                str(k) for k in kinds)
    return policies


def eligible(kind: str, feed_id: str, feed_kinds=None,
             atc_feed: str = ATC_FEED) -> bool:
    """Is this event kind, on this feed, popup-worthy?"""
    if kind not in POPUP_KINDS:
        return False
    if kind == "atc_emergency":
        return feed_id == atc_feed
    if feed_id == atc_feed:
        return False
    if feed_kinds:
        allowed = feed_kinds.get(feed_id)
        if allowed is not None:
            return kind in allowed
    return True


def summarize(kind: str, detail: dict, talkgroup: str | None) -> str:
    """One-line alert summary: label, first address, talkgroup."""
    if kind == "local_watch":
        # The place IS the headline for a local watch hit; the
        # triage detail carries the canonical place name.
        place = (detail.get("local_watch") or {}).get("place")
        summary = f"Local watch: {place}" if place else "Local watch"
        if talkgroup:
            summary += f" ({talkgroup})"
        return summary[:140]
    parts = [KIND_LABELS.get(kind, kind)]
    addresses = detail.get("addresses") or []
    if addresses:
        parts.append(addresses[0])
    summary = " · ".join(parts)
    if talkgroup:
        summary += f" ({talkgroup})"
    return summary[:140]


def _atomic_write(path: str, text: str) -> None:
    tmp = f"{path}.tmp-{os.getpid()}"
    with open(tmp, "w", encoding="utf-8") as fh:
        fh.write(text)
    os.replace(tmp, path)


class AlertProducer:
    def __init__(self, db_path=DEFAULT_DB, catalog_path=DEFAULT_CATALOG_DB,
                 state_path=DEFAULT_STATE, out_path=DEFAULT_OUT,
                 jsonl_path=DEFAULT_JSONL, start_at_now=True,
                 config_path=DEFAULT_CONFIG, feed_kinds=None,
                 atc_feed=ATC_FEED):
        self.atc_feed = atc_feed
        self.db_path = db_path
        self.catalog_path = catalog_path
        self.state_path = state_path
        self.out_path = out_path
        self.jsonl_path = jsonl_path
        self.start_at_now = start_at_now
        self.feed_kinds = (feed_kinds if feed_kinds is not None
                           else load_feed_alert_kinds(config_path))
        self.watermark: int | None = None
        self.alerts: dict[str, dict] = {}
        self._load_state()

    # -- state ------------------------------------------------------

    def _load_state(self) -> None:
        try:
            with open(self.state_path, encoding="utf-8") as fh:
                state = json.load(fh)
        except (OSError, ValueError):
            return
        self.watermark = state.get("watermark")
        for alert in state.get("alerts", []):
            self.alerts[alert["id"]] = alert

    def _save_state(self) -> None:
        state = {"watermark": self.watermark,
                 "alerts": list(self.alerts.values())}
        _atomic_write(self.state_path,
                      json.dumps(state, indent=1, sort_keys=True))

    # -- store reads --------------------------------------------------

    def _connect_ro(self, path: str) -> sqlite3.Connection:
        con = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=5)
        con.execute("PRAGMA busy_timeout = 5000")
        con.row_factory = sqlite3.Row
        return con

    def _max_event_id(self) -> int:
        con = self._connect_ro(self.db_path)
        try:
            row = con.execute(
                "SELECT COALESCE(MAX(id), 0) FROM events").fetchone()
            return int(row[0])
        finally:
            con.close()

    def _read_new_events(self) -> list[dict] | None:
        """Events past the watermark, or None if the store is busy."""
        try:
            con = self._connect_ro(self.db_path)
            try:
                rows = con.execute(
                    "SELECT id, feed_id, kind, at, segment_id, excerpt,"
                    " detail FROM events WHERE id > ? ORDER BY id",
                    (self.watermark or 0,)).fetchall()
            finally:
                con.close()
        except sqlite3.Error as exc:
            print(f"alert-producer: store read failed ({exc}); "
                  "skipping cycle", file=sys.stderr)
            return None
        events = []
        for row in rows:
            try:
                detail = json.loads(row["detail"] or "{}")
            except ValueError:
                detail = {}
            events.append({
                "id": int(row["id"]), "feed_id": row["feed_id"],
                "kind": row["kind"], "at": float(row["at"]),
                "excerpt": row["excerpt"] or "", "detail": detail,
                "talkgroup": detail.get("talkgroup"),
            })
        return events

    def _thread_map(self, now: float) -> dict[int, str | None]:
        """event_id -> catalog thread_id (None for singletons)."""
        mapping: dict[int, str | None] = {}
        if not self.catalog_path or not os.path.exists(self.catalog_path):
            return mapping
        try:
            con = self._connect_ro(self.catalog_path)
            try:
                rows = con.execute(
                    "SELECT thread_id, event_ids FROM recordings"
                    " WHERE event_ids IS NOT NULL"
                    "   AND event_ids NOT IN ('', '[]')"
                    "   AND started_at > ?", (now - 86400.0,)).fetchall()
            finally:
                con.close()
        except sqlite3.Error:
            return mapping
        for row in rows:
            try:
                ids = json.loads(row["event_ids"] or "[]")
            except ValueError:
                continue
            for eid in ids:
                mapping[int(eid)] = row["thread_id"] or None
        return mapping

    # -- grouping -----------------------------------------------------

    def _find_attach(self, ev: dict, thread_id: str | None) -> dict | None:
        best = None
        for alert in self.alerts.values():
            if alert["feed"] != ev["feed_id"]:
                continue
            if ev["at"] < alert["at"] - 30.0:
                continue
            if ev["at"] - alert["last_at"] > CHAIN_GAP_S:
                continue
            if ev["at"] - alert["at"] > MAX_SPAN_S:
                continue
            if thread_id and alert.get("thread_id"):
                if alert["thread_id"] == thread_id:
                    return alert
                continue
            if alert.get("talkgroup") and ev.get("talkgroup") \
                    and alert["talkgroup"] == ev["talkgroup"]:
                if best is None or alert["last_at"] > best["last_at"]:
                    best = alert
        return best

    def _apply_event(self, ev: dict, thread_id: str | None) -> None:
        alert = self._find_attach(ev, thread_id)
        if alert is None:
            aid = thread_id or (
                f"{ev['feed_id']}:{ev.get('talkgroup') or 'unknown'}"
                f":{ev['kind']}:{int(ev['at'])}")
            alert = {
                "id": aid, "kind": ev["kind"], "severity": "high",
                "feed": ev["feed_id"], "talkgroup": ev.get("talkgroup"),
                "summary": summarize(ev["kind"], ev["detail"],
                                     ev.get("talkgroup")),
                "excerpt": ev["excerpt"][:160],
                "at": ev["at"], "last_at": ev["at"],
                "expires": ev["at"] + EXPIRY_S,
                "thread_id": thread_id, "excerpt_at": ev["at"],
                "event_ids": [ev["id"]],
            }
            self.alerts[aid] = alert
            self._append_history(alert, "fired")
            return
        alert["event_ids"].append(ev["id"])
        if thread_id and not alert.get("thread_id"):
            alert["thread_id"] = thread_id
        alert["last_at"] = max(alert["last_at"], ev["at"])
        alert["expires"] = alert["last_at"] + EXPIRY_S
        new_pri = KIND_PRIORITY.get(ev["kind"], 0)
        cur_pri = KIND_PRIORITY.get(alert["kind"], 0)
        if new_pri > cur_pri:
            alert["kind"] = ev["kind"]
            alert["excerpt"] = ev["excerpt"][:160]
            alert["excerpt_at"] = ev["at"]
            alert["summary"] = summarize(ev["kind"], ev["detail"],
                                         alert.get("talkgroup"))
            self._append_history(alert, "escalated")
        elif ev["kind"] == alert["kind"] and ev["at"] > alert["excerpt_at"]:
            alert["excerpt"] = ev["excerpt"][:160]
            alert["excerpt_at"] = ev["at"]
            alert["summary"] = summarize(ev["kind"], ev["detail"],
                                         alert.get("talkgroup"))

    # -- outputs --------------------------------------------------------

    @staticmethod
    def _public(alert: dict) -> dict:
        return {
            "id": alert["id"], "kind": alert["kind"],
            "severity": alert["severity"], "feed": alert["feed"],
            "talkgroup": alert.get("talkgroup"),
            "summary": alert["summary"], "excerpt": alert["excerpt"],
            "at": alert["at"], "expires": alert["expires"],
        }

    def _append_history(self, alert: dict, marker: str) -> None:
        if not self.jsonl_path:
            return
        line = dict(self._public(alert))
        line["history"] = marker
        line["thread_id"] = alert.get("thread_id")
        with open(self.jsonl_path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(line, sort_keys=True) + "\n")

    def _write_out(self, now: float) -> None:
        live = [self._public(a) for a in self.alerts.values()
                if a["expires"] > now]
        live.sort(key=lambda a: a["at"], reverse=True)
        payload = {"updated": int(now), "alerts": live}
        _atomic_write(self.out_path,
                      json.dumps(payload, indent=1, sort_keys=True) + "\n")

    # -- main loop ------------------------------------------------------

    def poll_once(self, now: float | None = None) -> int:
        """One poll cycle. Returns the number of events consumed."""
        now = time.time() if now is None else now
        if self.watermark is None:
            if self.start_at_now:
                try:
                    self.watermark = self._max_event_id()
                except sqlite3.Error:
                    self.watermark = 0
            else:
                self.watermark = 0
            self._save_state()
        events = self._read_new_events()
        if events is None:
            return 0
        threads = self._thread_map(now)
        consumed = 0
        for ev in events:
            self.watermark = max(self.watermark, ev["id"])
            consumed += 1
            if eligible(ev["kind"], ev["feed_id"], self.feed_kinds,
                        self.atc_feed):
                self._apply_event(ev, threads.get(ev["id"]))
        # Retire expired alerts from the live set (history is in the
        # jsonl; the state file only carries what can still extend).
        self.alerts = {aid: a for aid, a in self.alerts.items()
                       if a["expires"] > now}
        self._write_out(now)
        self._save_state()
        return consumed

    def run(self, poll_s: float = 15.0) -> None:
        print(f"alert-producer up: db={self.db_path} out={self.out_path} "
              f"poll={poll_s}s", flush=True)
        while True:
            try:
                self.poll_once()
            except Exception as exc:  # keep the producer alive
                print(f"alert-producer: poll failed ({exc!r}); "
                      "continuing", file=sys.stderr, flush=True)
            time.sleep(poll_s)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="scanner-alert-producer")
    ap.add_argument("--db", default=DEFAULT_DB)
    ap.add_argument("--catalog-db", default=DEFAULT_CATALOG_DB)
    ap.add_argument("--state", default=DEFAULT_STATE)
    ap.add_argument("--out", default=DEFAULT_OUT)
    ap.add_argument("--jsonl", default=DEFAULT_JSONL)
    ap.add_argument("--config", default=DEFAULT_CONFIG,
                    help="scanner config carrying per-feed alert_kinds "
                         "policies (loaded once at startup)")
    ap.add_argument("--atc-feed", default=ATC_FEED,
                    help="feed id of the ATC feed (its emergencies "
                         "surface; its other kinds never do)")
    ap.add_argument("--poll", type=float, default=15.0)
    ap.add_argument("--once", action="store_true",
                    help="one poll cycle, then exit")
    ap.add_argument("--replay", action="store_true",
                    help="offline proof against a store copy: watermark "
                         "0, now pinned to the newest event, one pass")
    args = ap.parse_args(argv)

    producer = AlertProducer(
        db_path=args.db, catalog_path=args.catalog_db,
        state_path=args.state, out_path=args.out, jsonl_path=args.jsonl,
        config_path=args.config, start_at_now=not args.replay,
        atc_feed=args.atc_feed)
    if args.replay:
        newest = producer._max_event_id()
        con = producer._connect_ro(args.db)
        try:
            row = con.execute(
                "SELECT COALESCE(MAX(at), 0) FROM events").fetchone()
            now = float(row[0])
        finally:
            con.close()
        producer.poll_once(now=now)
        print(f"alert-producer replay: newest event id {newest}, "
              f"now pinned to {now:.0f}; wrote {args.out}")
        return 0
    if args.once:
        producer.poll_once()
        return 0
    producer.run(poll_s=args.poll)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
