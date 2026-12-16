"""glossary.py - the scanner's living jargon store.

Radio jargon that is not easy to understand gets tagged as it
is heard, researched, and kept in a database with what it is
thought to mean and how confident that reading is - and the
less confident entries get RE-VISITED every time the term is
heard again. Every claim carries its basis, its evidence, who
decided it, and a confidence: the same governed-knowledge
discipline as the rest of the kit, while the segment store is
a rolling transcript store.

The glossary lives in its own SQLite file (the "freqdb" -
beside a deployment's frequency/identification data if it
keeps one). Tables:

  glossary_terms        one row per term: meaning, basis,
                        scope, confidence, status, decider,
                        match pattern.
  glossary_evaluations  every evaluation of a term, kept as
                        history; the term row always reflects
                        the newest.
  glossary_instances    every observed occurrence in a
                        transcript segment; accrual is
                        idempotent per (term, segment).
  glossary_candidate_hits
                        pre-glossary tracking for recurring
                        opaque tokens (code <n>, signal <n>,
                        10-<n>, repeated all-caps
                        abbreviations); at threshold a token
                        is promoted to a candidate term.
  glossary_meta         sweep bookkeeping (the segment-id
                        watermark).

Statuses: candidate (sweep-proposed, unresearched) ->
inferred (a meaning on record from corpus evidence and/or
research, short of confirmation) -> confirmed (an official
source documents the term, or the operator settles it).
Bases: official | corpus-inferred | operator.

REVISIT RULE: a term below 'confirmed' becomes DUE for
re-evaluation when it accrues REVISIT_TRIGGER (3) or more new
instances past the count its current evaluation rests on. Due
terms surface in the sweep report as proposals with their new
contexts attached - nothing auto-promotes. Re-evaluation,
including a fresh check of reachable public sources (whose
findings are stored in the evaluation's evidence JSON, or the
fact that no source speaks), is recorded with
record_evaluation().

Feeds whose transcripts are not public-safety jargon (an ATC
feed, say) can be excluded from accrual via run_sweep's
excluded_feeds - deployment configuration, since which feeds
those are is local knowledge.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sqlite3
import sys
from datetime import datetime
from zoneinfo import ZoneInfo

REVISIT_TRIGGER = 3
"""New instances past the evaluated count that make a term DUE."""

CANDIDATE_THRESHOLD = 3
"""Distinct segments before a code/signal/10-code token is proposed."""

ABBR_THRESHOLD = 5
"""Distinct segments before an all-caps abbreviation is proposed
(a higher bar: abbreviations are noisier than code-shaped tokens)."""

DEFAULT_SWEEP_LIMIT = 2500
"""Segments scanned per sweep run (bounded; the watermark makes the
next run continue where this one stopped)."""

# Feeds whose transcripts are not public-safety jargon (an ATC
# feed, say) can be excluded from accrual. Deployment-specific:
# the server passes the configured list (scanner.glossary
# .excluded_feeds) into run_sweep; the default excludes nothing.
EXCLUDED_FEEDS: tuple = ()
"""Feeds the sweep never reads (see the module docstring, D11)."""

_SCHEMA = """
CREATE TABLE IF NOT EXISTS glossary_terms (
  id INTEGER PRIMARY KEY,
  term TEXT NOT NULL,
  term_key TEXT NOT NULL,
  pattern TEXT,
  meaning TEXT NOT NULL DEFAULT '',
  basis TEXT NOT NULL DEFAULT 'corpus-inferred',
  scope TEXT,
  confidence REAL NOT NULL DEFAULT 0.1,
  status TEXT NOT NULL DEFAULT 'candidate',
  decided_by TEXT NOT NULL,
  eval_instance_count INTEGER NOT NULL DEFAULT 0,
  last_evaluated_at TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  active INTEGER NOT NULL DEFAULT 1
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_glossary_terms_key
  ON glossary_terms(term_key) WHERE active = 1;
CREATE TABLE IF NOT EXISTS glossary_evaluations (
  id INTEGER PRIMARY KEY,
  term_id INTEGER NOT NULL REFERENCES glossary_terms(id),
  kind TEXT NOT NULL,
  outcome TEXT NOT NULL,
  meaning TEXT,
  basis TEXT,
  confidence REAL,
  status TEXT,
  reasoning TEXT NOT NULL,
  evidence TEXT,
  decided_by TEXT NOT NULL,
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_glossary_eval_term
  ON glossary_evaluations(term_id, created_at);
CREATE TABLE IF NOT EXISTS glossary_instances (
  id INTEGER PRIMARY KEY,
  term_id INTEGER NOT NULL REFERENCES glossary_terms(id),
  segment_id INTEGER,
  feed_id TEXT NOT NULL,
  started_at REAL NOT NULL,
  talkgroup TEXT,
  external_id TEXT,
  text TEXT NOT NULL,
  source TEXT NOT NULL DEFAULT 'sweep',
  created_at TEXT NOT NULL,
  UNIQUE(term_id, segment_id)
);
CREATE INDEX IF NOT EXISTS idx_glossary_inst_term
  ON glossary_instances(term_id, started_at);
CREATE TABLE IF NOT EXISTS glossary_candidate_hits (
  term_key TEXT NOT NULL,
  term TEXT NOT NULL,
  kind TEXT NOT NULL,
  segment_id INTEGER NOT NULL,
  feed_id TEXT NOT NULL,
  started_at REAL NOT NULL,
  talkgroup TEXT,
  external_id TEXT,
  text TEXT NOT NULL,
  PRIMARY KEY (term_key, segment_id)
);
CREATE TABLE IF NOT EXISTS glossary_meta (
  key TEXT PRIMARY KEY,
  value TEXT NOT NULL
);
"""

_TZ = ZoneInfo("UTC")


def now_iso() -> str:
    """Timestamp in the freqdb's house format (ISO, local offset)."""
    return datetime.now(_TZ).isoformat(timespec="seconds")


def normalize_key(term: str) -> str:
    """Canonical lookup key: lowercase, separators collapsed to one
    space ('Code-50', 'CODE  50' and 'code_50' are the same term)."""
    return re.sub(r"\s+", " ", re.sub(r"[-_]+", " ", term.lower())).strip()


def default_pattern(term: str) -> str:
    """A matching regex derived from the term text: words joined by
    flexible separators, with an optional plural 's' when the last
    word is a number ('code 50' also hears 'code 50s')."""
    words = normalize_key(term).split()
    parts = []
    for i, w in enumerate(words):
        parts.append(re.escape(w))
        if i < len(words) - 1:
            parts.append(r"[\s\-]*" if words[i + 1].isdigit()
                         else r"[\s\-]+")
    pat = r"\b" + "".join(parts)
    if words and words[-1].isdigit():
        pat += "s?"
    return pat + r"\b"


def ensure_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(_SCHEMA)
    conn.commit()


def _row(d: sqlite3.Row | None) -> dict | None:
    return dict(d) if d is not None else None


def get_term(conn: sqlite3.Connection, term: str) -> dict | None:
    return _row(conn.execute(
        "SELECT * FROM glossary_terms WHERE term_key=? AND active=1",
        (normalize_key(term),)).fetchone())


def instance_count(conn: sqlite3.Connection, term_id: int) -> int:
    return conn.execute(
        "SELECT COUNT(*) FROM glossary_instances WHERE term_id=?",
        (term_id,)).fetchone()[0]


def mark_evaluated(conn: sqlite3.Connection, term_id: int) -> None:
    """Rest the term's evaluation on every instance accrued so far."""
    conn.execute(
        "UPDATE glossary_terms SET eval_instance_count=?, "
        "last_evaluated_at=?, updated_at=? WHERE id=?",
        (instance_count(conn, term_id), now_iso(), now_iso(), term_id))


def add_term(conn: sqlite3.Connection, *, term: str, meaning: str,
             basis: str, scope: str | None, confidence: float,
             status: str, decided_by: str, reasoning: str,
             evidence: dict | None = None, pattern: str | None = None,
             kind: str = "initial", outcome: str | None = None) -> int:
    """Create a term and its initial evaluation. Returns the term id.
    Raises ValueError if an active term with the same key exists."""
    if get_term(conn, term) is not None:
        raise ValueError(f"glossary term already exists: {term!r}")
    ts = now_iso()
    cur = conn.execute(
        "INSERT INTO glossary_terms (term, term_key, pattern, meaning, "
        "basis, scope, confidence, status, decided_by, created_at, "
        "updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        (term, normalize_key(term), pattern or default_pattern(term),
         meaning, basis, scope, confidence, status, decided_by, ts, ts))
    term_id = cur.lastrowid
    if outcome is None:
        outcome = {"candidate": "proposed", "confirmed": "confirmed"}.get(
            status, "inferred")
    conn.execute(
        "INSERT INTO glossary_evaluations (term_id, kind, outcome, "
        "meaning, basis, confidence, status, reasoning, evidence, "
        "decided_by, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        (term_id, kind, outcome, meaning, basis, confidence, status,
         reasoning, json.dumps(evidence) if evidence is not None else None,
         decided_by, ts))
    conn.commit()
    return term_id


def record_instance(conn: sqlite3.Connection, term_id: int,
                    segment: dict, source: str = "sweep") -> bool:
    """Accrue one observed occurrence. Idempotent per segment:
    returns True only when the instance is new."""
    cur = conn.execute(
        "INSERT OR IGNORE INTO glossary_instances (term_id, segment_id, "
        "feed_id, started_at, talkgroup, external_id, text, source, "
        "created_at) VALUES (?,?,?,?,?,?,?,?,?)",
        (term_id, segment.get("id"), segment["feed_id"],
         segment["started_at"], segment.get("talkgroup"),
         segment.get("external_id"), segment["text"], source, now_iso()))
    conn.commit()
    return cur.rowcount > 0


def record_evaluation(conn: sqlite3.Connection, term: str, *,
                      outcome: str, reasoning: str, decided_by: str,
                      meaning: str | None = None,
                      confidence: float | None = None,
                      status: str | None = None,
                      basis: str | None = None,
                      evidence: dict | None = None,
                      kind: str = "revisit") -> int:
    """Append a re-evaluation and refresh the term's current view to
    it. The evaluation record snapshots the resulting meaning /
    confidence / status / basis, and the term's revisit bookkeeping
    is rested on every instance accrued so far. Returns the
    evaluation id."""
    row = get_term(conn, term)
    if row is None:
        raise ValueError(f"unknown glossary term: {term!r}")
    new_meaning = meaning if meaning is not None else row["meaning"]
    new_conf = confidence if confidence is not None else row["confidence"]
    new_status = status if status is not None else row["status"]
    new_basis = basis if basis is not None else row["basis"]
    ts = now_iso()
    cur = conn.execute(
        "INSERT INTO glossary_evaluations (term_id, kind, outcome, "
        "meaning, basis, confidence, status, reasoning, evidence, "
        "decided_by, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        (row["id"], kind, outcome, new_meaning, new_basis, new_conf,
         new_status, reasoning,
         json.dumps(evidence) if evidence is not None else None,
         decided_by, ts))
    conn.execute(
        "UPDATE glossary_terms SET meaning=?, basis=?, confidence=?, "
        "status=?, decided_by=?, updated_at=? WHERE id=?",
        (new_meaning, new_basis, new_conf, new_status, decided_by, ts,
         row["id"]))
    mark_evaluated(conn, row["id"])
    conn.commit()
    return cur.lastrowid


def due_terms(conn: sqlite3.Connection) -> list[dict]:
    """Terms below 'confirmed' whose accrued instances have outrun
    their current evaluation by REVISIT_TRIGGER or more, each with
    its newest not-yet-evaluated contexts attached."""
    out = []
    for r in conn.execute(
            "SELECT * FROM glossary_terms WHERE active=1 "
            "AND status != 'confirmed' ORDER BY term_key").fetchall():
        total = instance_count(conn, r["id"])
        new = total - r["eval_instance_count"]
        if new < REVISIT_TRIGGER:
            continue
        contexts = [dict(x) for x in conn.execute(
            "SELECT segment_id, feed_id, started_at, talkgroup, text "
            "FROM glossary_instances WHERE term_id=? "
            "ORDER BY started_at DESC LIMIT ?", (r["id"], min(new, 5)))]
        out.append({**dict(r), "instance_count": total,
                    "new_instances": new, "due": True,
                    "contexts": contexts})
    return out


# --------------------------------------------------------------------------
# candidate detection

_ABBR_STOPLIST = {
    "AM", "PM", "ET", "EST", "EDT", "UTC", "GMT", "US", "USA", "MA",
    "OK", "TV", "FM", "GPS", "ATM", "ETA", "MPH", "SUV", "DC", "II",
    "III", "IV", "AD", "BC",
}

_CANDIDATE_REGEXES = [
    ("code", re.compile(r"\bcode[\s\-]?(\d{1,3})s?\b", re.IGNORECASE),
     lambda m: (f"Code {int(m.group(1))}", f"code {int(m.group(1))}")),
    ("signal", re.compile(r"\bsignal[\s\-]?(\d{1,3})s?\b", re.IGNORECASE),
     lambda m: (f"Signal {int(m.group(1))}", f"signal {int(m.group(1))}")),
    ("ten", re.compile(r"\b10[\s\-](\d{1,2})\b"),
     lambda m: (f"10-{int(m.group(1))}", f"10 {int(m.group(1))}")),
    ("abbr", re.compile(r"\b[A-Z]{2,5}\b"),
     lambda m: (m.group(0), m.group(0).lower())),
]


def _candidate_threshold(kind: str) -> int:
    return ABBR_THRESHOLD if kind == "abbr" else CANDIDATE_THRESHOLD


def _scan_candidates(conn: sqlite3.Connection, segment: dict,
                     known_keys: set[str]) -> None:
    text = segment["text"]
    for kind, rx, keyfn in _CANDIDATE_REGEXES:
        for m in rx.finditer(text):
            if kind == "abbr" and m.group(0) in _ABBR_STOPLIST:
                continue
            term, key = keyfn(m)
            if key in known_keys:
                continue
            conn.execute(
                "INSERT OR IGNORE INTO glossary_candidate_hits "
                "(term_key, term, kind, segment_id, feed_id, started_at, "
                "talkgroup, external_id, text) VALUES (?,?,?,?,?,?,?,?,?)",
                (key, term, kind, segment.get("id"), segment["feed_id"],
                 segment["started_at"], segment.get("talkgroup"),
                 segment.get("external_id"), text))


def _promote_candidates(conn: sqlite3.Connection) -> list[dict]:
    """Promote tokens whose distinct-segment hits reached threshold
    to candidate terms, moving their hits into instances."""
    promoted = []
    rows = conn.execute(
        "SELECT term_key, term, kind, COUNT(DISTINCT segment_id) AS n "
        "FROM glossary_candidate_hits GROUP BY term_key, term, kind "
        "ORDER BY n DESC").fetchall()
    for r in rows:
        if r["n"] < _candidate_threshold(r["kind"]):
            continue
        if get_term(conn, r["term_key"]) is not None:
            conn.execute(
                "DELETE FROM glossary_candidate_hits WHERE term_key=?",
                (r["term_key"],))
            continue
        term_id = add_term(
            conn, term=r["term"], meaning="", basis="corpus-inferred",
            scope=None, confidence=0.1, status="candidate",
            decided_by="glossary_sweep",
            reasoning=(
                f"Recurring opaque token proposed by the accrual sweep: "
                f"{r['n']} distinct segments at promotion. Unresearched; "
                f"the first evaluation should check the reachable public "
                f"sources and the accrued contexts."),
            evidence={"promoted_from": "glossary_candidate_hits",
                      "kind": r["kind"], "segments_at_promotion": r["n"]})
        hits = conn.execute(
            "SELECT * FROM glossary_candidate_hits WHERE term_key=? "
            "ORDER BY started_at", (r["term_key"],)).fetchall()
        for h in hits:
            record_instance(conn, term_id, {
                "id": h["segment_id"], "feed_id": h["feed_id"],
                "started_at": h["started_at"], "talkgroup": h["talkgroup"],
                "external_id": h["external_id"], "text": h["text"],
            }, source="sweep")
        conn.execute(
            "DELETE FROM glossary_candidate_hits WHERE term_key=?",
            (r["term_key"],))
        promoted.append({"term": r["term"], "term_key": r["term_key"],
                         "instances": len(hits)})
    conn.commit()
    return promoted


# --------------------------------------------------------------------------
# the accrual sweep

def _meta_get(conn: sqlite3.Connection, key: str) -> str | None:
    r = conn.execute(
        "SELECT value FROM glossary_meta WHERE key=?", (key,)).fetchone()
    return r[0] if r else None


def _meta_set(conn: sqlite3.Connection, key: str, value: str) -> None:
    conn.execute(
        "INSERT INTO glossary_meta (key, value) VALUES (?,?) "
        "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
        (key, value))


def run_sweep(freqdb_path: str, store_path: str,
              limit: int = DEFAULT_SWEEP_LIMIT,
              report_path: str | None = None,
              excluded_feeds: tuple = EXCLUDED_FEEDS,
              seed_terms: list | None = None) -> dict:
    """One bounded, idempotent accrual pass: scan segments newer
    than the stored watermark for known-term occurrences (accrued as
    instances) and for candidate jargon (tracked, then proposed at
    threshold), advance the watermark, and report what is DUE for
    re-evaluation. Re-running over the same window adds nothing
    twice: instances and candidate hits are unique per segment, and
    the watermark only moves forward."""
    db = sqlite3.connect(freqdb_path, timeout=15.0)
    db.row_factory = sqlite3.Row
    ensure_schema(db)
    for seed in seed_terms or []:
        seed_term(db, seed)
    db.commit()
    store = sqlite3.connect(f"file:{store_path}?mode=ro", uri=True)
    store.row_factory = sqlite3.Row

    wm_from = int(_meta_get(db, "segment_watermark") or 0)
    segments = store.execute(
        "SELECT id, feed_id, started_at, talkgroup, external_id, text "
        "FROM segments WHERE id > ? ORDER BY id LIMIT ?",
        (wm_from, limit)).fetchall()
    store.close()

    terms = []
    for r in db.execute(
            "SELECT * FROM glossary_terms WHERE active=1").fetchall():
        pat = r["pattern"] or default_pattern(r["term"])
        try:
            rx = re.compile(pat, re.IGNORECASE)
        except re.error:
            rx = re.compile(default_pattern(r["term"]), re.IGNORECASE)
        terms.append((r, rx))
    known_keys = {r["term_key"] for r, _ in terms}

    new_instances: dict[str, int] = {}
    wm_to = wm_from
    for seg in segments:
        wm_to = max(wm_to, seg["id"])
        if seg["feed_id"] in excluded_feeds:
            continue
        s = dict(seg)
        for r, rx in terms:
            if rx.search(s["text"]) and record_instance(db, r["id"], s):
                new_instances[r["term"]] = \
                    new_instances.get(r["term"], 0) + 1
        _scan_candidates(db, s, known_keys)
    promoted = _promote_candidates(db)
    _meta_set(db, "segment_watermark", str(wm_to))
    db.commit()

    totals = {r["term"]: instance_count(db, r["id"]) for r, _ in terms}
    for p in promoted:
        row = get_term(db, p["term_key"])
        if row is not None:
            totals[row["term"]] = instance_count(db, row["id"])
    report = {
        "ran_at": now_iso(),
        "watermark_from": wm_from,
        "watermark_to": wm_to,
        "segments_scanned": len(segments),
        "new_instances": new_instances,
        "instance_totals": totals,
        "new_candidates": promoted,
        "due": [{k: d[k] for k in ("term", "term_key", "status", "basis",
                                   "confidence", "instance_count",
                                   "new_instances", "contexts")}
                for d in due_terms(db)],
    }
    db.close()
    if report_path:
        os.makedirs(os.path.dirname(report_path), exist_ok=True)
        with open(report_path, "w") as f:
            json.dump(report, f, indent=2)
    return report


# --------------------------------------------------------------------------
# read path (used by scanner_mcp.app_api)

def _term_json(conn: sqlite3.Connection, row: sqlite3.Row) -> dict:
    total = instance_count(conn, row["id"])
    new = total - row["eval_instance_count"]
    return {
        "term": row["term"], "term_key": row["term_key"],
        "meaning": row["meaning"], "basis": row["basis"],
        "scope": row["scope"], "confidence": row["confidence"],
        "status": row["status"], "decided_by": row["decided_by"],
        "instance_count": total, "new_instances": new,
        "due": row["status"] != "confirmed" and new >= REVISIT_TRIGGER,
        "last_evaluated_at": row["last_evaluated_at"],
        "created_at": row["created_at"], "updated_at": row["updated_at"],
    }


def list_terms(conn: sqlite3.Connection, limit: int,
               offset: int) -> tuple[list[dict], int]:
    total = conn.execute(
        "SELECT COUNT(*) FROM glossary_terms WHERE active=1").fetchone()[0]
    rows = conn.execute(
        "SELECT * FROM glossary_terms WHERE active=1 "
        "ORDER BY term_key LIMIT ? OFFSET ?", (limit, offset)).fetchall()
    return [_term_json(conn, r) for r in rows], total


def _json_col(value) -> object:
    if value is None:
        return None
    try:
        return json.loads(value)
    except (TypeError, ValueError):
        return value


def term_detail(conn: sqlite3.Connection, term: str) -> dict | None:
    row = conn.execute(
        "SELECT * FROM glossary_terms WHERE term_key=? AND active=1",
        (normalize_key(term),)).fetchone()
    if row is None:
        return None
    out = _term_json(conn, row)
    out["evaluations"] = [{
        "id": r["id"], "kind": r["kind"], "outcome": r["outcome"],
        "meaning": r["meaning"], "basis": r["basis"],
        "confidence": r["confidence"], "status": r["status"],
        "reasoning": r["reasoning"], "evidence": _json_col(r["evidence"]),
        "decided_by": r["decided_by"], "created_at": r["created_at"],
    } for r in conn.execute(
        "SELECT * FROM glossary_evaluations WHERE term_id=? "
        "ORDER BY id DESC", (row["id"],)).fetchall()]
    out["instances"] = [{
        "segment_id": r["segment_id"], "feed_id": r["feed_id"],
        "started_at": r["started_at"], "talkgroup": r["talkgroup"],
        "external_id": r["external_id"], "text": r["text"],
        "source": r["source"],
    } for r in conn.execute(
        "SELECT * FROM glossary_instances WHERE term_id=? "
        "ORDER BY started_at DESC LIMIT 20", (row["id"],)).fetchall()]
    return out


# --------------------------------------------------------------------------
# Code 50 — the first citizen, and the worked example of the loop

def seed_term(db: sqlite3.Connection, seed: dict) -> dict:
    """Insert one operator-supplied seed term (idempotent).

    Seed terms are how a deployment's local knowledge enters
    the glossary: a term whose meaning the operator already
    knows from their own corpus work, recorded with its basis
    and reasoning like any other evaluation. They come from
    configuration (scanner.glossary.seed_terms: dicts with
    term, meaning, and optionally basis / scope / confidence
    / status / pattern / reasoning) - the kit ships none,
    because a seed term is by definition one deployment's
    local finding. Returns {term_id, created}."""
    ensure_schema(db)
    existing = get_term(db, seed["term"])
    if existing is not None:
        return {"term_id": existing["id"], "created": False}
    term_id = add_term(
        db, term=seed["term"], meaning=seed.get("meaning", ""),
        basis=seed.get("basis", "corpus-inferred"),
        scope=seed.get("scope"), confidence=seed.get("confidence"),
        status=seed.get("status", "inferred"),
        decided_by=seed.get("decided_by", "operator"),
        pattern=seed.get("pattern"),
        reasoning=seed.get("reasoning"),
        evidence=seed.get("evidence"))
    mark_evaluated(db, term_id)
    db.commit()
    return {"term_id": term_id, "created": True}


# --------------------------------------------------------------------------
# CLI

def _default_freqdb() -> str:
    return os.environ.get("SCANNER_GLOSSARY_DB", "glossary.db")


def _default_store() -> str:
    return os.environ.get("SCANNER_STORE_DB", "scanner.db")


def _default_report() -> str:
    return os.environ.get("SCANNER_GLOSSARY_REPORT",
                          "glossary-sweep-report.md")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        prog="scanner-glossary",
        description="Enrichment glossary: store, accrual sweep, "
                    "revisit bookkeeping.")
    ap.add_argument("--freqdb", default=_default_freqdb())
    ap.add_argument("--store", default=_default_store())
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("init", help="create the glossary tables")
    p_seed = sub.add_parser(
        "seed", help="insert one seed term from a JSON file "
                     "(keys: term, meaning, basis, scope, "
                     "confidence, status, pattern, reasoning)")
    p_seed.add_argument("file")
    p_sweep = sub.add_parser("sweep", help="run one accrual sweep")
    p_sweep.add_argument("--limit", type=int, default=DEFAULT_SWEEP_LIMIT)
    p_sweep.add_argument("--report", default=_default_report())
    p_sweep.add_argument("--json", action="store_true")
    sub.add_parser("due", help="list terms due for re-evaluation")
    p_ev = sub.add_parser("evaluate", help="record a re-evaluation")
    p_ev.add_argument("--term", required=True)
    p_ev.add_argument("--outcome", required=True,
                      choices=["consistent", "refined", "contradicted",
                               "confirmed", "proposed", "inferred"])
    p_ev.add_argument("--reasoning", required=True)
    p_ev.add_argument("--decided-by", required=True)
    p_ev.add_argument("--meaning")
    p_ev.add_argument("--confidence", type=float)
    p_ev.add_argument("--status",
                      choices=["candidate", "inferred", "confirmed"])
    p_ev.add_argument("--basis",
                      choices=["official", "corpus-inferred", "operator"])
    p_ev.add_argument("--evidence-json")
    p_ev.add_argument("--kind", default="revisit")
    p_show = sub.add_parser("show", help="show one term as JSON")
    p_show.add_argument("term")
    args = ap.parse_args(argv)

    db = sqlite3.connect(args.freqdb, timeout=15.0)
    db.row_factory = sqlite3.Row
    ensure_schema(db)

    if args.cmd == "init":
        print(f"glossary schema ready in {args.freqdb}")
    elif args.cmd == "seed":
        with open(args.file) as f:
            seed = json.load(f)
        out = seed_term(db, seed)
        print(json.dumps(out, indent=2))
    elif args.cmd == "sweep":
        report = run_sweep(args.freqdb, args.store, limit=args.limit,
                           report_path=args.report)
        if args.json:
            print(json.dumps(report, indent=2))
        else:
            print(f"glossary sweep {report['ran_at']}")
            print(f"segments scanned: {report['segments_scanned']} "
                  f"(watermark {report['watermark_from']} -> "
                  f"{report['watermark_to']})")
            for term, n in report["new_instances"].items():
                print(f"new instances: {term} +{n} "
                      f"(total {report['instance_totals'].get(term)})")
            for c in report["new_candidates"]:
                print(f"new candidate: {c['term']} "
                      f"({c['instances']} instances)")
            if report["due"]:
                for d in report["due"]:
                    print(f"DUE for re-evaluation: {d['term']} "
                          f"(status {d['status']}, confidence "
                          f"{d['confidence']}, +{d['new_instances']} "
                          f"new instances)")
            else:
                print("due for re-evaluation: none")
            print(f"report: {args.report}")
    elif args.cmd == "due":
        print(json.dumps(due_terms(db), indent=2))
    elif args.cmd == "evaluate":
        evidence = None
        if args.evidence_json:
            try:
                evidence = json.loads(args.evidence_json)
            except ValueError as e:
                print(f"invalid --evidence-json: {e}", file=sys.stderr)
                return 2
        ev_id = record_evaluation(
            db, args.term, outcome=args.outcome,
            reasoning=args.reasoning, decided_by=args.decided_by,
            meaning=args.meaning, confidence=args.confidence,
            status=args.status, basis=args.basis, evidence=evidence,
            kind=args.kind)
        print(f"evaluation {ev_id} recorded for {args.term!r}")
    elif args.cmd == "show":
        detail = term_detail(db, args.term)
        if detail is None:
            print(f"unknown term: {args.term!r}", file=sys.stderr)
            return 1
        print(json.dumps(detail, indent=2))
    db.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
