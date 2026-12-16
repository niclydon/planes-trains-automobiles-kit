"""store.py - the scanner store: one SQLite file for everything
the scanner modules persist.

Segments (one transcribed receiver call each) land here from
ingest; triage events are derived rows over segments; feed
state tracks per-feed ingest watermarks. The schema is part
of the kit's scanner API contract (docs/scanner-api.md):
client tools and the MCP surface read this file, and the
alert producer reads its events table read-only.

FTS5 full-text search over segment transcripts powers
scanner_search. Stdlib sqlite3 only.
"""

from __future__ import annotations

import json
import os
import sqlite3
import sys
import threading
import time

SCHEMA = """
CREATE TABLE IF NOT EXISTS segments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    feed_id TEXT NOT NULL,
    started_at REAL NOT NULL,
    ended_at REAL NOT NULL,
    text TEXT NOT NULL,
    talkgroup TEXT,
    external_id TEXT,
    created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS ingested_files (
    path TEXT PRIMARY KEY,
    feed_id TEXT NOT NULL,
    processed_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_segments_feed_time
    ON segments(feed_id, started_at);
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    feed_id TEXT NOT NULL,
    kind TEXT NOT NULL,
    at REAL NOT NULL,
    segment_id INTEGER,
    excerpt TEXT NOT NULL,
    detail TEXT NOT NULL DEFAULT '{}',
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_events_time ON events(at);
CREATE INDEX IF NOT EXISTS idx_events_kind ON events(kind, at);
CREATE TABLE IF NOT EXISTS feed_state (
    feed_id TEXT PRIMARY KEY,
    status TEXT NOT NULL DEFAULT 'unknown',
    last_audio_at REAL,
    last_segment_at REAL,
    last_error TEXT,
    chunks_total INTEGER NOT NULL DEFAULT 0,
    segments_total INTEGER NOT NULL DEFAULT 0,
    updated_at REAL NOT NULL
);
"""


class Store:
    def __init__(self, path: str):
        self.path = path
        self._lock = threading.Lock()
        self._db = sqlite3.connect(path, check_same_thread=False,
                                   timeout=15.0)
        self._db.row_factory = sqlite3.Row
        with self._lock:
            self._db.execute("PRAGMA journal_mode=WAL")
            self._db.executescript(SCHEMA)
            self._migrate()
            self._has_fts = self._init_fts()
            self._db.commit()

    def _migrate(self):
        """Additive migrations for stores created by earlier builds."""
        cols = {r[1] for r in self._db.execute(
            "PRAGMA table_info(segments)")}
        for col in ("talkgroup", "external_id"):
            if col not in cols:
                self._db.execute(
                    f"ALTER TABLE segments ADD COLUMN {col} TEXT")

    def _init_fts(self) -> bool:
        try:
            self._db.execute(
                "CREATE VIRTUAL TABLE IF NOT EXISTS segments_fts "
                "USING fts5(text, content='segments', content_rowid='id')")
            self._db.execute(
                "CREATE TRIGGER IF NOT EXISTS segments_ai AFTER INSERT "
                "ON segments BEGIN INSERT INTO segments_fts(rowid, text) "
                "VALUES (new.id, new.text); END")
            self._db.execute(
                "CREATE TRIGGER IF NOT EXISTS segments_ad AFTER DELETE "
                "ON segments BEGIN DELETE FROM segments_fts "
                "WHERE rowid = old.id; END")
            return True
        except sqlite3.Error:
            return False

    def close(self):
        with self._lock:
            self._db.close()

    # -- feed state ---------------------------------------------------
    def set_feed_state(self, feed_id: str, status: str, *,
                       last_audio_at=None, last_segment_at=None,
                       last_error=None, add_chunks=0, add_segments=0):
        now = time.time()
        with self._lock:
            self._db.execute(
                "INSERT INTO feed_state(feed_id, status, updated_at) "
                "VALUES(?, ?, ?) ON CONFLICT(feed_id) DO NOTHING",
                (feed_id, status, now))
            sets = ["status = ?", "updated_at = ?"]
            vals = [status, now]
            if last_audio_at is not None:
                sets.append("last_audio_at = ?")
                vals.append(last_audio_at)
            if last_segment_at is not None:
                sets.append("last_segment_at = ?")
                vals.append(last_segment_at)
            # last_error: pass a string to set, False to clear, None to keep
            if last_error is not None:
                sets.append("last_error = ?")
                vals.append(last_error if last_error else None)
            if add_chunks:
                sets.append("chunks_total = chunks_total + ?")
                vals.append(add_chunks)
            if add_segments:
                sets.append("segments_total = segments_total + ?")
                vals.append(add_segments)
            vals.append(feed_id)
            self._db.execute(
                f"UPDATE feed_state SET {', '.join(sets)} WHERE feed_id = ?",
                vals)
            self._db.commit()

    def feed_states(self) -> list[dict]:
        with self._lock:
            rows = self._db.execute(
                "SELECT * FROM feed_state ORDER BY feed_id").fetchall()
        return [dict(r) for r in rows]

    # -- segments & events ---------------------------------------------
    def add_segment(self, feed_id: str, started_at: float, ended_at: float,
                    text: str, talkgroup: str | None = None,
                    external_id: str | None = None) -> int:
        with self._lock:
            cur = self._db.execute(
                "INSERT INTO segments(feed_id, started_at, ended_at, "
                "text, talkgroup, external_id, created_at) "
                "VALUES(?, ?, ?, ?, ?, ?, ?)",
                (feed_id, started_at, ended_at, text, talkgroup,
                 external_id, time.time()))
            self._db.commit()
            return int(cur.lastrowid)

    # -- watch-directory bookkeeping ------------------------------------
    def file_ingested(self, path: str) -> bool:
        with self._lock:
            row = self._db.execute(
                "SELECT 1 FROM ingested_files WHERE path = ?",
                (path,)).fetchone()
        return row is not None

    def mark_file_ingested(self, path: str, feed_id: str):
        with self._lock:
            self._db.execute(
                "INSERT OR IGNORE INTO ingested_files(path, feed_id, "
                "processed_at) VALUES(?, ?, ?)",
                (path, feed_id, time.time()))
            self._db.commit()

    def talkgroups(self) -> list[dict]:
        with self._lock:
            rows = self._db.execute(
                "SELECT talkgroup, feed_id, COUNT(*) AS n, "
                "MAX(started_at) AS last_at FROM segments "
                "WHERE talkgroup IS NOT NULL GROUP BY talkgroup, feed_id "
                "ORDER BY talkgroup").fetchall()
        return [dict(r) for r in rows]

    def add_event(self, feed_id: str, kind: str, at: float,
                  segment_id: int | None, excerpt: str, detail: dict) -> int:
        with self._lock:
            cur = self._db.execute(
                "INSERT INTO events(feed_id, kind, at, segment_id, "
                "excerpt, detail, created_at) VALUES(?, ?, ?, ?, ?, ?, ?)",
                (feed_id, kind, at, segment_id, excerpt,
                 json.dumps(detail), time.time()))
            self._db.commit()
            return int(cur.lastrowid)

    def recent_segments(self, feed_id=None, since=None, limit=50) -> list[dict]:
        q = "SELECT * FROM segments WHERE 1=1"
        vals: list = []
        if feed_id:
            q += " AND feed_id = ?"
            vals.append(feed_id)
        if since is not None:
            q += " AND started_at >= ?"
            vals.append(since)
        q += " ORDER BY started_at DESC LIMIT ?"
        vals.append(int(limit))
        with self._lock:
            rows = self._db.execute(q, vals).fetchall()
        return [dict(r) for r in rows]

    def events(self, kind=None, feed_id=None, since=None,
               limit=50) -> list[dict]:
        q = "SELECT * FROM events WHERE 1=1"
        vals: list = []
        if kind:
            q += " AND kind = ?"
            vals.append(kind)
        if feed_id:
            q += " AND feed_id = ?"
            vals.append(feed_id)
        if since is not None:
            q += " AND at >= ?"
            vals.append(since)
        q += " ORDER BY at DESC LIMIT ?"
        vals.append(int(limit))
        with self._lock:
            rows = self._db.execute(q, vals).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            try:
                d["detail"] = json.loads(d.get("detail") or "{}")
            except json.JSONDecodeError:
                d["detail"] = {}
            out.append(d)
        return out

    def search(self, query: str, feed_id=None, limit=50) -> list[dict]:
        with self._lock:
            if self._has_fts:
                try:
                    q = ("SELECT s.* FROM segments_fts f "
                         "JOIN segments s ON s.id = f.rowid "
                         "WHERE segments_fts MATCH ?")
                    vals: list = [query]
                    if feed_id:
                        q += " AND s.feed_id = ?"
                        vals.append(feed_id)
                    q += " ORDER BY s.started_at DESC LIMIT ?"
                    vals.append(int(limit))
                    rows = self._db.execute(q, vals).fetchall()
                    return [dict(r) for r in rows]
                except sqlite3.Error:
                    pass  # malformed FTS query: fall through to LIKE
            q = "SELECT * FROM segments WHERE text LIKE ?"
            vals = [f"%{query}%"]
            if feed_id:
                q += " AND feed_id = ?"
                vals.append(feed_id)
            q += " ORDER BY started_at DESC LIMIT ?"
            vals.append(int(limit))
            rows = self._db.execute(q, vals).fetchall()
            return [dict(r) for r in rows]

    def context(self, start: float, end: float, feed_id=None,
                place: str | None = None, limit=200) -> list[dict]:
        q = ("SELECT * FROM segments WHERE ended_at >= ? "
             "AND started_at <= ?")
        vals: list = [start, end]
        if feed_id:
            q += " AND feed_id = ?"
            vals.append(feed_id)
        if place:
            q += " AND text LIKE ?"
            vals.append(f"%{place}%")
        q += " ORDER BY started_at ASC LIMIT ?"
        vals.append(int(limit))
        with self._lock:
            rows = self._db.execute(q, vals).fetchall()
        return [dict(r) for r in rows]

    def counts(self) -> dict:
        with self._lock:
            seg = self._db.execute("SELECT COUNT(*) FROM segments").fetchone()[0]
            ev = self._db.execute("SELECT COUNT(*) FROM events").fetchone()[0]
        return {"segments": int(seg), "events": int(ev)}

    def prune(self, retention_days: float,
              now: float | None = None) -> int:
        """Delete segments past retention; return how many were
        removed. Bare age delete: segments older than
        retention_days (by ended_at) go. Deployments that need
        protected segments keep them by choosing a retention
        that covers them - there is no pin exemption here."""
        cutoff = (now or time.time()) - retention_days * 86400
        with self._lock:
            cur = self._db.execute(
                "DELETE FROM segments WHERE ended_at < ?", (cutoff,))
            self._db.commit()
            return int(cur.rowcount)
