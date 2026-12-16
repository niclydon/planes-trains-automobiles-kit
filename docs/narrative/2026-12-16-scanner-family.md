# The scanner family joins the kit

2026-12-16. The sky side of the kit has had a deliberate hole
in it since the layered-display port: the page knew how to
draw scanner alert cards, but the kit had no producer for
them, because the producer's other half - a whole scanner
program of receivers, transcription, triage, and a jargon
glossary - lived outside. This port brings that program in as
a module family, `src/scanner/`, generalized the same way as
every port before it: the machinery is the kit's, the local
knowledge is configuration.

## What came in

The store (one SQLite file: segments, events, feed state,
FTS5 search), watch-directory ingest of per-call recordings
with JSON sidecars, deterministic regex triage with the
two-tier local watch, the aviation phraseology layer for ATC
feeds, the living glossary (terms, evaluations, an accrual
sweep, revisit bookkeeping), the alert producer, alert-frame
capture, and an MCP server with the family's seven read tools
(status, feeds, talkgroups, recent, events, search, context)
on the kit's shared MCP base. The contract is written down in
`docs/scanner-api.md`.

## What generalization took

Almost everything local turned out to be data wearing code's
clothes. The estate's ASR stem-variant table (the ways its
transcriber garbles its harbour and neighbourhood names) is
now an empty config table with a setter. The glossary's one
hard-coded seed term - a state-police code from one airport's
details channel - became a `seed_terms` config list, because
a seed term is by definition one deployment's corpus finding;
the kit ships none. The glossary's excluded feed and the
producer's ATC feed id became parameters. The store lost two
couplings that were never scanner concerns: a viewer
catalog's prune exemption and a sky-matcher enrichment hook.
Transcription itself is a callable the deployment supplies -
backends are local choices (a local model server, a cloud
API, a test double), so the kit ships the contract, not a
backend.

Two behaviours were pinned by tests while porting, because
they are easy to get wrong silently: events carry their
talkgroup in their detail (the producer chains incidents on
it, and ingest now stamps it), and a chain of same-talkgroup
events is ONE incident whose kind is the chain's
highest-priority member.

## The boundary

The family is own-receiver only, and the docs say so in the
module docstring, the API contract, and the config loader,
which rejects a hosted-source feed kind with the reason.
There is no Broadcastify Calls client and no OpenMHz client
in the kit, and no content from either belongs in the store:
Calls content is licensed for the subscriber's own use and
never shareable, and hosted-stream audio is not yours to
capture or transcribe. The estate runs those integrations
beside its kit deployment; the kit itself stays clean of
them.

## The overlay, closed

With the producer in the kit, the layered page's scanner
overlay is ported too: the layered server serves the
producer's file verbatim at `/scanner-alerts.json` (invalid
producer output serves a valid empty state, never an error),
the feed carries the live high-severity cards as
`scanner_alerts`, and the page stacks up to three cards under
the train cards. The local-watch tiers that can raise those
cards come from `scanner.triage.local_watch` config - the
example's are Seattle places.

Tests: 24 new across the family and the overlay seam. Suite
258; smoke green; privacy scan clean.
