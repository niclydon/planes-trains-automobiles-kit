#!/usr/bin/env python3
"""alert_frames.py - alert-triggered map frame capture.

Watches the sky poller's alert stream (alerts.jsonl) and, for
every NEW alert, archives the map frame the display is
showing (the rendered map image, refreshed on the renderer's
own cycle) into an archive directory, plus one follow-up
frame 90 s later. The alert can fire up to a render cycle
before the aircraft's tag reaches the glass, so the pair
brackets the moment: the first frame is the panel at alert
time, the follow-up is the panel once the tag is up.

It lives in the scanner family because it consumes the same
alert contract as the scanner overlay (and its priority field
is the familiarity scoring's): an alert whose priority is
"low" (a familiar regular, per flights/pass_analysis.py) is
skipped - no capture, no follow-up - with the verdict logged.
Protected, high, and normal alerts capture as before, and an
alert with no priority field at all captures too: the skip is
opt-in by the field's presence.

Index contract (consumers read this directory read-only,
newest first, filterable by reason):

  <archive>/
    <alert_id>.png          frame at alert time
    <alert_id>_plus90.png   follow-up frame, +90 s
    frames.jsonl            APPEND-ONLY, one JSON object per
                            FRAME (never edited, never
                            rewritten). A follow-up is its own
                            line with the same alert_id and
                            kind="followup"; the alert-time
                            frame has kind="alert".
    frames-pruned.jsonl     append-only prune audit log (see
                            retention below). Kept OUT of
                            frames.jsonl so that file stays
                            strictly one-object-per-frame.
    watcher_state.json      the watcher's own persisted state
                            (alerts.jsonl byte offset, pending
                            follow-ups, and the set of captured
                            alert/kind keys, which makes a
                            mid-poll crash restart-safe). Not
                            consumer data.

Each frames.jsonl record:
  alert_id, kind ("alert"|"followup"), at, at_epoch, hex,
  callsign, type, operator_display (null when the alert record
  carries none), reasons, distance_km, alt_ft, frame_file
  (basename), frame_generated_at / frame_generated_at_epoch
  (mtime of the source frame, i.e. when the panel image was
  rendered), captured_at / captured_at_epoch (when the watcher
  copied it).

State and seeding: the byte offset into alerts.jsonl persists
in watcher_state.json, so a restart never re-captures. On the
very first start (no state file) the offset seeds at
end-of-file: history is NOT backfilled. A truncated/rotated
alerts file (size < offset) resets the offset to 0.

Retention: frames are a few MB each. Frames older than
RETENTION_DAYS (180) are pruned hourly: the PNG is deleted
and the prune is appended to frames-pruned.jsonl. The
frames.jsonl record itself is kept, per the append-only
contract; consumers can tell a pruned frame by its missing
file / the prune log.

Failure isolation: the watcher only READS alerts.jsonl and
the map image and writes only inside the archive directory. A
failed capture (missing frame, disk error, malformed alert
line) is logged and skipped; the watcher never crashes the
loop and can never break the monitor or the renderer.

Run standalone:  python3 -m scanner.alert_frames
  --alerts <alerts.jsonl> --frame <map.png> --archive <dir>
Paths are constructor parameters throughout; the defaults
below are relative to the deployment's data directory.
"""

import argparse
import json
import os
import shutil
import sys
import time

BASE = os.getcwd()
ALERTS_PATH = os.path.join(BASE, "alerts.jsonl")
FRAME_SRC = os.path.join(BASE, "map.png")
OUT_DIR = os.path.join(BASE, "alert-frames")
INDEX_PATH = os.path.join(OUT_DIR, "frames.jsonl")
PRUNED_PATH = os.path.join(OUT_DIR, "frames-pruned.jsonl")
STATE_PATH = os.path.join(OUT_DIR, "watcher_state.json")

FOLLOWUP_DELAY_S = 90          # second frame, +90 s after the alert
RETENTION_DAYS = 180           # frames older than this are pruned
POLL_INTERVAL_S = 5            # loop cadence
PRUNE_INTERVAL_S = 3600        # prune sweep cadence inside the loop


def _iso(epoch):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(epoch))


def _safe_name(alert_id):
    keep = [c if (c.isalnum() or c in "-_") else "_" for c in str(alert_id)]
    return "".join(keep) or "unknown"


class FrameWatcher:
    """Tails alerts.jsonl and archives Skywatch frames per alert.

    All paths and the clock are injectable so tests can run the
    whole watcher against a copied fixture tree.
    """

    def __init__(self, alerts_path=ALERTS_PATH, frame_src=FRAME_SRC,
                 out_dir=OUT_DIR, followup_delay=FOLLOWUP_DELAY_S,
                 retention_days=RETENTION_DAYS, now_fn=time.time,
                 log_fn=None):
        self.alerts_path = alerts_path
        self.frame_src = frame_src
        self.out_dir = out_dir
        self.index_path = os.path.join(out_dir, "frames.jsonl")
        self.pruned_path = os.path.join(out_dir, "frames-pruned.jsonl")
        self.state_path = os.path.join(out_dir, "watcher_state.json")
        self.followup_delay = followup_delay
        self.retention_days = retention_days
        self.now_fn = now_fn
        self.log = log_fn or (lambda msg: print(msg, flush=True))
        self.state = None

    # -- state ----------------------------------------------------

    def _load_state(self):
        if self.state is not None:
            return self.state
        state = None
        try:
            with open(self.state_path, "r", encoding="utf-8") as fh:
                state = json.load(fh)
        except (OSError, ValueError):
            state = None
        if not isinstance(state, dict) or "offset" not in state:
            # First start: seed at end-of-file, never backfill.
            try:
                offset = os.path.getsize(self.alerts_path)
            except OSError:
                offset = 0
            state = {"offset": offset, "pending": [], "captured": []}
            self.state = state
            self._save_state()
            self.log("alert_frames: seeded at alerts.jsonl offset %d "
                     "(no backfill)" % offset)
        else:
            state.setdefault("pending", [])
            state.setdefault("captured", [])
            self.state = state
        return self.state

    def _save_state(self):
        tmp = self.state_path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(self.state, fh)
        os.replace(tmp, self.state_path)

    # -- capture --------------------------------------------------

    def _capture(self, alert, kind):
        """Copy the current frame for one alert; append its record.

        Returns the index record, or None if the capture failed
        (failure is logged, never raised).
        """
        alert_id = alert.get("id")
        if not alert_id:
            self.log("alert_frames: alert without id, skipped: %r" % (alert,))
            return None
        suffix = "_plus90" if kind == "followup" else ""
        frame_name = _safe_name(alert_id) + suffix + ".png"
        dest = os.path.join(self.out_dir, frame_name)
        try:
            src_mtime = os.path.getmtime(self.frame_src)
            tmp = dest + ".tmp"
            shutil.copyfile(self.frame_src, tmp)
            os.replace(tmp, dest)
        except OSError as exc:
            self.log("alert_frames: capture failed for %s (%s): %s"
                     % (alert_id, kind, exc))
            return None
        now = self.now_fn()
        record = {
            "alert_id": alert_id,
            "kind": kind,
            "at": alert.get("at"),
            "at_epoch": alert.get("at_epoch"),
            "hex": alert.get("hex"),
            "callsign": alert.get("callsign"),
            "type": alert.get("type"),
            "operator_display": alert.get("operator_display"),
            "reasons": alert.get("reasons"),
            "distance_km": alert.get("distance_km"),
            "alt_ft": alert.get("alt_ft"),
            "frame_file": frame_name,
            "frame_generated_at": _iso(src_mtime),
            "frame_generated_at_epoch": src_mtime,
            "captured_at": _iso(now),
            "captured_at_epoch": now,
        }
        with open(self.index_path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(record) + "\n")
        self.log("alert_frames: captured %s (%s) -> %s"
                 % (alert_id, kind, frame_name))
        return record

    # -- polling ----------------------------------------------------

    def _read_new_alerts(self):
        """Return (alerts, new_offset) for complete new lines."""
        state = self._load_state()
        offset = state["offset"]
        try:
            size = os.path.getsize(self.alerts_path)
        except OSError:
            return [], offset
        if size < offset:
            # File truncated or rotated; start over from the top.
            self.log("alert_frames: alerts.jsonl shrank (%d < %d), "
                     "resetting offset" % (size, offset))
            offset = 0
        if size == offset:
            return [], offset
        alerts = []
        with open(self.alerts_path, "rb") as fh:
            fh.seek(offset)
            data = fh.read()
        # Only complete (newline-terminated) lines are consumed;
        # a partial trailing line is left for the next poll.
        last_nl = data.rfind(b"\n")
        if last_nl < 0:
            return [], offset
        consumed = data[:last_nl + 1]
        for raw in consumed.splitlines():
            raw = raw.strip()
            if not raw:
                continue
            try:
                alerts.append(json.loads(raw.decode("utf-8")))
            except (ValueError, UnicodeDecodeError) as exc:
                self.log("alert_frames: malformed alert line skipped: %s"
                         % exc)
        return alerts, offset + len(consumed)

    def poll_once(self):
        """One poll: capture new alerts and any due follow-ups.

        Returns the list of index records written this poll.
        """
        os.makedirs(self.out_dir, exist_ok=True)
        state = self._load_state()
        now = self.now_fn()
        written = []
        alerts, new_offset = self._read_new_alerts()
        captured = set(state["captured"])
        for alert in alerts:
            key = "%s|alert" % alert.get("id")
            if key in captured:
                continue  # already captured before a mid-poll crash
            if alert.get("priority") == "low":
                # Familiarity deprioritization (item (ae)): a
                # routine regular's alert is on record in
                # alerts.jsonl with its verdict; the frame
                # archive stands down for it - no capture, no
                # follow-up - and the id is marked handled so a
                # restart does not reconsider it.
                captured.add(key)
                self.log("alert_frames: skipped low-priority "
                         "alert %s (familiarity %s)"
                         % (alert.get("id"),
                            (alert.get("familiarity") or {})
                            .get("verdict")))
                continue
            record = self._capture(alert, "alert")
            if record is not None:
                written.append(record)
                captured.add(key)
                state["pending"].append({
                    "due": now + self.followup_delay,
                    "alert": alert,
                })
        state["offset"] = new_offset
        # Due follow-ups (persisted, so a restart inside the 90 s
        # window still takes the second frame).
        still_pending = []
        for item in state["pending"]:
            if now >= item.get("due", 0):
                key = "%s|followup" % (item.get("alert") or {}).get("id")
                if key not in captured:
                    record = self._capture(item.get("alert") or {},
                                           "followup")
                    if record is not None:
                        written.append(record)
                        captured.add(key)
            else:
                still_pending.append(item)
        state["captured"] = sorted(captured)
        state["pending"] = still_pending
        self._save_state()
        return written

    # -- retention --------------------------------------------------

    def prune(self):
        """Delete frame PNGs older than the retention window.

        The frames.jsonl record is kept (append-only contract);
        each prune is appended to frames-pruned.jsonl instead.
        Returns the number of frames pruned.
        """
        if not os.path.exists(self.index_path):
            return 0
        cutoff = self.now_fn() - self.retention_days * 86400
        pruned = 0
        with open(self.index_path, "r", encoding="utf-8") as fh:
            records = [json.loads(line) for line in fh if line.strip()]
        for record in records:
            captured = record.get("captured_at_epoch")
            frame_name = record.get("frame_file")
            if captured is None or not frame_name:
                continue
            if captured >= cutoff:
                continue
            path = os.path.join(self.out_dir, frame_name)
            if not os.path.exists(path):
                continue  # already pruned
            try:
                os.remove(path)
            except OSError as exc:
                self.log("alert_frames: prune failed for %s: %s"
                         % (frame_name, exc))
                continue
            entry = {
                "alert_id": record.get("alert_id"),
                "kind": "pruned",
                "frame_file": frame_name,
                "captured_at_epoch": captured,
                "pruned_at": _iso(self.now_fn()),
                "pruned_at_epoch": self.now_fn(),
            }
            with open(self.pruned_path, "a", encoding="utf-8") as fh:
                fh.write(json.dumps(entry) + "\n")
            pruned += 1
            self.log("alert_frames: pruned %s (captured %s)"
                     % (frame_name, record.get("captured_at")))
        return pruned


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--loop", action="store_true",
                        help="poll forever (systemd service mode)")
    parser.add_argument("--once", action="store_true",
                        help="single poll, then exit")
    args = parser.parse_args(argv)

    watcher = FrameWatcher()
    if args.once:
        watcher.poll_once()
        return 0
    # Default and --loop: run forever, pruning hourly. Every
    # failure inside a poll is contained so the loop survives.
    last_prune = 0.0
    while True:
        try:
            watcher.poll_once()
            if time.time() - last_prune >= PRUNE_INTERVAL_S:
                watcher.prune()
                last_prune = time.time()
        except Exception as exc:  # failure isolation: never die
            print("alert_frames: poll error: %r" % (exc,), flush=True)
        time.sleep(POLL_INTERVAL_S)


if __name__ == "__main__":
    sys.exit(main())
