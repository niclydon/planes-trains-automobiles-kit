"""The kit's scanner family: own-receiver radio, end to end.

Modules:

  store          the SQLite segment/event store (the contract
                 every other piece reads)
  ingest         watch-directory ingest of receiver call
                 files into the store
  triage         deterministic event classification over
                 transcripts, incl. the two-tier local watch
  atc            the aviation phraseology layer for ATC feeds
  glossary       the living jargon store: terms, evaluations,
                 the accrual sweep, revisit bookkeeping
  alert_producer store events -> grouped incidents -> the
                 scanner-alerts JSON the display overlay reads
  alert_frames   map-frame capture around sky alerts
  server         the MCP surface (scanner_* tools)

Boundary, stated plainly: this family is OWN-RECEIVER ONLY.
It ingests recordings from your own receivers and files. It
has no Broadcastify Calls client and no OpenMHz client, and
no content from either service belongs in it: Calls content
is licensed for the subscriber's own use and is never
shareable, and hosted-stream audio is not yours to
redistribute. If you run those services, run them beside the
kit, not inside it. See docs/scanner-api.md.
"""
