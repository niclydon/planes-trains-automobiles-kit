"""ingest.py - own-receiver recordings into the scanner store.

Two ingest shapes, both from your own receivers:

  FileSource        one local audio file (any format ffmpeg
                    reads), decoded in full - the test and
                    one-off shape.
  DirectorySource   a watch directory of per-call recordings
                    (the trunk-recorder / SDR file-drop
                    pattern): each audio file is one call,
                    with an optional JSON sidecar of the same
                    stem carrying metadata such as talkgroup
                    and start_time.

ingest_files() is the pipeline over a source: decode each new
call to 16 kHz mono PCM, hand the PCM to a TRANSCRIBER the
deployment supplies, store the transcript as one segment, run
triage over it, and record the events. The transcriber is a
callable pcm_bytes -> text (or -> [(offset_s, text), ...] for
chunked backends); speech-to-text backends are deployment
choices (a local model server, a cloud API, a test double),
so the kit ships the contract, not a backend. A call file is
marked ingested only after its segment lands, so a crash
mid-file re-ingests that file rather than losing it.

There is intentionally no live-stream source and no hosted
calls-API source: see scanner/__init__.py for the boundary.
"""

from __future__ import annotations

import json
import os
import subprocess
from dataclasses import dataclass, field

from . import triage as triage_mod

FFMPEG_DECODE = ["ffmpeg", "-v", "error", "-nostdin",
                 "-i", "{input}", "-ac", "1", "-ar", "16000",
                 "-f", "s16le", "-"]
BLOCK = 32768
AUDIO_EXTS = (".wav", ".mp3", ".m4a", ".ogg", ".flac")
SAMPLE_RATE = 16000


class SourceError(Exception):
    pass


def decode_file_to_pcm(path: str) -> bytes:
    if not os.path.exists(path):
        raise SourceError(f"audio file not found: {path}")
    cmd = [p if p != "{input}" else path for p in FFMPEG_DECODE]
    try:
        proc = subprocess.run(cmd, capture_output=True, timeout=600)
    except OSError as exc:
        raise SourceError(f"cannot start ffmpeg: {exc}") from exc
    if proc.returncode != 0:
        raise SourceError(
            f"ffmpeg could not decode {path}: "
            f"{proc.stderr[-300:].decode('utf-8', 'replace').strip()}")
    return proc.stdout


def pcm_blocks(pcm: bytes):
    for i in range(0, len(pcm), BLOCK):
        yield pcm[i:i + BLOCK]


class FileSource:
    kind = "file"

    def __init__(self, path: str):
        self.path = path

    def scan(self):
        started = os.path.getmtime(self.path)
        return [CallFile(path=self.path, started_at=started,
                         metadata={})]

    def blocks(self):
        yield from pcm_blocks(decode_file_to_pcm(self.path))


@dataclass
class CallFile:
    """One per-call recording found in a watch directory."""
    path: str
    started_at: float
    metadata: dict = field(default_factory=dict)

    @property
    def talkgroup(self) -> str | None:
        tg = self.metadata.get("talkgroup")
        return str(tg) if tg not in (None, "") else None

    @property
    def external_id(self) -> str | None:
        cid = self.metadata.get("call_id") or self.metadata.get("id")
        if cid not in (None, ""):
            return str(cid)
        return os.path.splitext(os.path.basename(self.path))[0]


def _parse_time(value) -> float | None:
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        try:
            return float(value)
        except ValueError:
            pass
        try:
            from datetime import datetime
            return datetime.fromisoformat(
                value.replace("Z", "+00:00")).timestamp()
        except ValueError:
            return None
    return None


class DirectorySource:
    kind = "watch_dir"

    def __init__(self, directory: str):
        self.directory = directory

    def scan(self) -> list[CallFile]:
        """All call files currently in the directory, oldest
        first. The store tracks which ones it has ingested."""
        if not os.path.isdir(self.directory):
            raise SourceError(
                f"watch directory not found: {self.directory}")
        calls = []
        for name in sorted(os.listdir(self.directory)):
            if not name.lower().endswith(AUDIO_EXTS):
                continue
            path = os.path.join(self.directory, name)
            meta: dict = {}
            sidecar = os.path.splitext(path)[0] + ".json"
            if os.path.exists(sidecar):
                try:
                    with open(sidecar, "r", encoding="utf-8") as fh:
                        meta = json.load(fh) or {}
                except (OSError, json.JSONDecodeError):
                    meta = {}
            started = _parse_time(
                meta.get("start_time") or meta.get("timestamp"))
            if started is None:
                started = os.path.getmtime(path)
            calls.append(CallFile(path=path, started_at=started,
                                  metadata=meta))
        calls.sort(key=lambda c: c.started_at)
        return calls


def _transcribe(transcriber, pcm: bytes) -> list[tuple[float, str]]:
    """Normalize a transcriber result to [(offset_s, text)]."""
    out = transcriber(pcm)
    if out is None:
        return []
    if isinstance(out, str):
        return [(0.0, out)] if out.strip() else []
    rows = []
    for item in out:
        if isinstance(item, str):
            rows.append((0.0, item))
        else:
            off, text = item
            rows.append((float(off), str(text)))
    return [(o, t) for o, t in rows if t and t.strip()]


def ingest_files(store, feed_id: str, source, transcriber,
                 extra_rules: dict | None = None,
                 local_watch: dict | None = None) -> dict:
    """Ingest every not-yet-ingested call from a source.

    Returns {"files": n, "segments": n, "events": n,
    "errors": [str]}. Per-file failures are collected, never
    raised: one bad recording must not stall a watch
    directory. Triage runs per segment with the deployment's
    extra rules and local-watch geography."""
    stats = {"files": 0, "segments": 0, "events": 0, "errors": []}
    for call in source.scan():
        if store.file_ingested(call.path):
            continue
        try:
            pcm = decode_file_to_pcm(call.path)
            duration_s = len(pcm) / 2.0 / SAMPLE_RATE
            for offset_s, text in _transcribe(transcriber, pcm):
                started = call.started_at + offset_s
                seg_id = store.add_segment(
                    feed_id, started, started + duration_s, text,
                    talkgroup=call.talkgroup,
                    external_id=call.external_id)
                stats["segments"] += 1
                for ev in triage_mod.triage_segment(
                        text, extra_rules=extra_rules,
                        local_watch=local_watch):
                    detail = dict(ev.get("detail") or {})
                    # The talkgroup rides in the event detail:
                    # the alert producer chains incidents on it.
                    detail["talkgroup"] = call.talkgroup
                    store.add_event(
                        feed_id, ev["kind"], started, seg_id,
                        ev.get("excerpt", ""), detail)
                    stats["events"] += 1
            store.mark_file_ingested(call.path, feed_id)
            store.set_feed_state(feed_id, status="ok",
                                 last_segment_at=call.started_at)
            stats["files"] += 1
        except Exception as exc:
            stats["errors"].append(f"{call.path}: {exc}")
            try:
                store.set_feed_state(feed_id, status="error",
                                     last_error=str(exc))
            except Exception:
                pass
    return stats
