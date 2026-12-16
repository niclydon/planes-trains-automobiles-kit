# The scanner API contract

The scanner family (`src/scanner/`) turns recordings from
your own receivers into transcripts, triage events, a jargon
glossary, and display alert cards. This document is the
contract client apps build against: the store schema, the
alert JSON, the MCP tools, and the producer/overlay seam.
Everything here is stable in the same sense as the rest of the
kit: fields are added, not renamed.

## The boundary (read this first)

The kit scanner is **own-receiver only**. It ingests audio
files your own receivers recorded (watch directories, single
files). It has no Broadcastify Calls client and no OpenMHz
client, and no content from either service belongs in the
store: Calls content is licensed for the subscriber's own use
and is never shareable or re-exportable, and hosted-stream
audio is not yours to capture, transcribe, or redistribute.
A config that names a hosted source kind fails at load with
that explanation. If you run those services, run them beside
the kit, not inside it.

## Pipeline shape

```
watch dir ──> ingest ──> store (SQLite) ──> alert producer ──> scanner-alerts.json
              │              │                                        │
              │              ├──> MCP tools (scanner/server.py)       └──> layered page overlay
              │              └──> glossary sweep (scanner/glossary.py)
              └── transcriber callable supplied by the deployment
```

Ingest (`scanner/ingest.py`) decodes each call file to 16 kHz
mono PCM with ffmpeg and hands the PCM to a transcriber
callable the deployment supplies: `pcm_bytes -> text`, or
`-> [(offset_s, text), ...]` for chunked backends. Speech
recognition is a deployment choice; the kit ships the
contract, not a backend. Each transcript chunk becomes one
segment; triage runs over it in the same pass and its events
land beside it.

## Store schema (`scanner/store.py`)

One SQLite file (config: `scanner.store_file` in the data
directory). Tables:

| table | rows |
| --- | --- |
| `segments` | one transcribed call (or chunk): `id, feed_id, started_at, ended_at, text, talkgroup, external_id, created_at` |
| `ingested_files` | watch-dir bookkeeping: `path, feed_id, processed_at` |
| `events` | one triage event: `id, feed_id, kind, at, segment_id, excerpt, detail (JSON), created_at` |
| `feed_state` | per-feed ingest state: `feed_id, status, last_audio_at, last_segment_at, last_error, chunks_total, segments_total, updated_at` |
| `segments_fts` | FTS5 index over segment text, when the SQLite build has FTS5 (search falls back to substring matching when it does not) |

Times are epoch seconds (UTC). `detail` is a JSON object;
for scanner events it carries `addresses` and `units`
extracted from the text, for ATC kinds the aviation layer's
fields (callsigns, runway, altitude, heading, squawk), and
for `local_watch` events a `local_watch` object with the
canonical `place`, its `tier`, the `surface` form matched,
and (tier 2) the gating `context_word`.

Retention: `Store.prune(retention_days)` deletes segments by
age; events persist past segment retention by design.

## Event kinds

Deterministic regex triage (`scanner/triage.py`), no model in
the ingest path. Shipped kinds: `working_fire`,
`structure_fire`, `search`, `pursuit`, `medevac`,
`rail_incident`, the ATC kinds `atc_emergency`, `go_around`,
`clearance_takeoff`, `clearance_landing`, and `local_watch`
(the two-tier place matcher). Deployments add or extend kinds
via `scanner.triage.extra_rules` (kind -> regex list) and
teach the place matcher their geography via
`scanner.triage.local_watch` and `stem_variants` (ASR garble
table; ships empty, it is local knowledge).

## The alert file (`scanner/alert_producer.py`)

The producer polls the store's events, groups them into
incidents (an optional catalog DB's `thread_map` when the
deployment keeps one, else deterministic feed+talkgroup
chaining), and writes the alert file atomically:

```json
{"updated": 1797500000.0,
 "alerts": [
   {"id": "alert-…", "kind": "working_fire",
    "severity": "high", "feed": "county-fire",
    "talkgroup": "Fire Dispatch",
    "summary": "Working fire · 1200 Martin Luther King Way (Fire Dispatch)",
    "excerpt": "…the matched sentence…",
    "at": 1797499900.0, "expires": 1797500500.0}]}
```

Each alert carries exactly nine fields: `id, kind, severity,
feed, talkgroup, summary, excerpt, at, expires`. `severity`
is `"high"` for every emitted card: the producer's popup-kind
table is the severity gate, and per-feed `alert_kinds`
allowlists (config) narrow it further. A card lives until
`expires` (10 minutes after its newest event).

## The overlay (display side)

The layered server serves the producer's file verbatim at
`/scanner-alerts.json` (a missing or unparseable file serves
a valid empty state, never an error), and the feed document
carries the live `severity == "high"` cards as its
`scanner_alerts` field; the page renders up to three as cards
stacked under the train cards. Client apps may consume either
surface: the file/route for the raw contract, the feed field
for the already-filtered live set.

## MCP tools (`scanner/server.py`)

Served by the kit's shared MCP base (same secret header as
the flights/transit services; config `services.scanner_mcp`):

| tool | args | returns |
| --- | --- | --- |
| `scanner_status` | – | per-feed ingest state + store totals |
| `scanner_feeds` | – | configured feeds (id, name, kind, notes, path) |
| `scanner_talkgroups` | – | talkgroups with segment counts, last heard |
| `scanner_recent` | `feed_id?`, `minutes=30`, `limit=50` | newest segments |
| `scanner_events` | `kind?`, `feed_id?`, `minutes?`, `limit=50` | triage events, newest first |
| `scanner_search` | `query`, `feed_id?`, `limit=50` | segments matching the query |
| `scanner_context` | `start`, `end` (ISO-8601), `feed_id?`, `place?`, `limit=200` | segments overlapping a window, oldest first |

Segment objects: `{id, feed_id, started_at, ended_at, text,
talkgroup, external_id}` with ISO-8601 times. Event objects:
`{id, feed_id, kind, at, excerpt, detail, segment_id}`.

## Glossary (`scanner/glossary.py`)

The jargon store is a second SQLite file (config:
`scanner.glossary_file`) with its own schema (`glossary_terms`,
`glossary_evaluations`, `glossary_instances`,
`glossary_candidate_hits`, `glossary_meta`) documented in the
module. The accrual sweep (`run_sweep`) walks new segments,
accrues term instances, promotes recurring opaque tokens to
candidate terms at threshold, and reports terms DUE for
re-evaluation (3+ new instances past the count their current
evaluation rests on). Nothing auto-promotes past candidate:
meanings are recorded by evaluations, with basis, evidence,
and decider, exactly like the rest of the kit's governed
knowledge. Seed terms - a deployment's own corpus findings -
come from `scanner.glossary.seed_terms` in config; the kit
ships none.
