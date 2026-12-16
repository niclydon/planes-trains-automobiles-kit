#!/usr/bin/env python3
"""server.py - the scanner MCP service (kit pattern).

The scanner family's MCP surface, folded into the kit rather
than standing as its own server: the same seven read tools
the family's tools have always exposed (status, feeds,
talkgroups, recent, events, search, context), served by
common/mcp_base.py's McpServer with the kit's shared-secret
header, reading the same SQLite store ingest writes. The
service holds no streams and no transcription state, so it
can be restarted freely.

Tools are read-only queries over the store. Ingest and the
alert producer are separate entry points (scanner/ingest.py,
scanner/alert_producer.py); a deployment runs them on its own
cadence beside this service.

Run:  python3 -m scanner.server --config config.yaml
"""

import argparse
import os
import sys
import time
from datetime import datetime, timezone

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from common.config import load_config  # noqa: E402
from common.mcp_base import McpServer  # noqa: E402
from scanner import config as scanner_config  # noqa: E402
from scanner.store import Store  # noqa: E402


def _iso(epoch):
    if epoch is None:
        return None
    return datetime.fromtimestamp(epoch, tz=timezone.utc).isoformat()


def _seg_view(row):
    return {
        "id": row["id"],
        "feed_id": row["feed_id"],
        "started_at": _iso(row["started_at"]),
        "ended_at": _iso(row["ended_at"]),
        "text": row["text"],
        "talkgroup": row.get("talkgroup"),
        "external_id": row.get("external_id"),
    }


def _event_view(row):
    return {
        "id": row["id"],
        "feed_id": row["feed_id"],
        "kind": row["kind"],
        "at": _iso(row["at"]),
        "excerpt": row["excerpt"],
        "detail": row.get("detail") or {},
        "segment_id": row.get("segment_id"),
    }


class ScannerService:
    """The scanner store, exposed. Constructed from the loaded
    kit config; the store opens lazily per call so a service
    started before the first ingest still answers."""

    def __init__(self, cfg):
        self.cfg = cfg
        self.store_path = scanner_config.store_path(cfg)
        self._store = None

    @property
    def store(self):
        if self._store is None:
            self._store = Store(self.store_path)
        return self._store

    # -- tools -------------------------------------------------

    def status(self):
        """Per-feed ingest state plus store totals."""
        states = {s["feed_id"]: s for s in self.store.feed_states()}
        feeds = []
        for feed in scanner_config.feeds(self.cfg):
            s = states.get(feed["id"], {})
            feeds.append({
                "feed_id": feed["id"],
                "name": feed.get("name") or feed["id"],
                "kind": feed["kind"],
                "status": s.get("status", "unknown"),
                "last_audio_at": _iso(s.get("last_audio_at")),
                "last_segment_at": _iso(s.get("last_segment_at")),
                "last_error": s.get("last_error"),
                "chunks_total": s.get("chunks_total", 0),
                "segments_total": s.get("segments_total", 0),
            })
        return {"feeds": feeds, "store": self.store.counts()}

    def feeds(self):
        """The configured feeds (own-receiver kinds only)."""
        return [{"id": f["id"], "name": f.get("name") or f["id"],
                 "kind": f["kind"], "notes": f.get("notes"),
                 "path": f.get("path")}
                for f in scanner_config.feeds(self.cfg)]

    def talkgroups(self):
        """Talkgroups seen in ingested per-call metadata, with
        segment counts and last-heard times."""
        return [{"talkgroup": r["talkgroup"], "feed_id": r["feed_id"],
                 "segments": r["n"], "last_at": _iso(r["last_at"])}
                for r in self.store.talkgroups()]

    def recent(self, feed_id=None, minutes=30, limit=50):
        """Most recent transcript segments, newest first."""
        since = time.time() - minutes * 60 if minutes else None
        return [_seg_view(r) for r in self.store.recent_segments(
            feed_id=feed_id, since=since, limit=limit)]

    def events(self, kind=None, feed_id=None, minutes=None, limit=50):
        """Flagged triage events, newest first. Events persist
        past transcript retention."""
        since = time.time() - minutes * 60 if minutes else None
        return [_event_view(r) for r in self.store.events(
            kind=kind, feed_id=feed_id, since=since, limit=limit)]

    def search(self, query, feed_id=None, limit=50):
        """Full-text search over stored transcript segments
        (FTS5 when available, substring otherwise)."""
        return [_seg_view(r) for r in self.store.search(
            query, feed_id=feed_id, limit=limit)]

    def context(self, start, end, feed_id=None, place=None,
                limit=200):
        """Transcript segments overlapping an ISO-8601 window,
        oldest first: the cross-reference primitive. Ask 'what
        was on the scanner while X was happening' with start /
        end around X, and optionally place (a street, town, or
        station name) to keep only segments mentioning it."""
        def parse(ts):
            return datetime.fromisoformat(
                ts.replace("Z", "+00:00")).timestamp()
        return [_seg_view(r) for r in self.store.context(
            parse(start), parse(end), feed_id=feed_id, place=place,
            limit=limit)]

    def tools(self):
        return {
            "scanner_status": (
                "Per-feed ingest state (status, last audio, last "
                "segment, last error, counters) plus store totals.",
                lambda a: self.status()),
            "scanner_feeds": (
                "The configured scanner feeds: id, name, kind "
                "(file or watch_dir), notes, path.",
                lambda a: self.feeds()),
            "scanner_talkgroups": (
                "Talkgroups seen in ingested per-call metadata, "
                "with segment counts and last-heard times.",
                lambda a: self.talkgroups()),
            "scanner_recent": (
                "Most recent transcript segments, newest first. "
                "Args: feed_id?, minutes (default 30), limit "
                "(default 50).",
                lambda a: self.recent(a.get("feed_id"),
                                      a.get("minutes", 30),
                                      a.get("limit", 50))),
            "scanner_events": (
                "Flagged triage events, newest first. Args: "
                "kind?, feed_id?, minutes?, limit (default 50).",
                lambda a: self.events(a.get("kind"), a.get("feed_id"),
                                      a.get("minutes"),
                                      a.get("limit", 50))),
            "scanner_search": (
                "Full-text search over stored transcript segments. "
                "Args: query, feed_id?, limit (default 50).",
                lambda a: self.search(a["query"], a.get("feed_id"),
                                      a.get("limit", 50))),
            "scanner_context": (
                "Segments overlapping an ISO-8601 window, oldest "
                "first. Args: start, end, feed_id?, place?, "
                "limit (default 200).",
                lambda a: self.context(a["start"], a["end"],
                                       a.get("feed_id"),
                                       a.get("place"),
                                       a.get("limit", 200))),
        }


def main(argv=None):
    ap = argparse.ArgumentParser(prog="scanner-mcp")
    ap.add_argument("--config",
                    default=os.environ.get("OVERHEAD_CONFIG"))
    args = ap.parse_args(argv)
    if not args.config:
        ap.error("--config or OVERHEAD_CONFIG is required")
    cfg = load_config(args.config)
    svc = ScannerService(cfg)
    svc_cfg = (cfg.get("services") or {}).get("scanner_mcp") or {}
    server = McpServer(
        "scanner-mcp", "1.0", svc.tools(),
        port=svc_cfg.get("port", 8080),
        bind_host=svc_cfg.get("host", "127.0.0.1"),
        secret_env=(cfg.get("services") or {}).get("secret_env"),
        audit_path=os.path.join(scanner_config.data_dir(cfg),
                                "scanner-mcp-audit.jsonl"),
    )
    server.run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
