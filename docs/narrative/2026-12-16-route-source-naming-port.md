# Route source naming: every route says who found it

2026-12-16. Ported from the reference deployment the same day
the fix landed there.

The route chain already asked its sources in the right order -
Flightradar24 live positions first, the adsbdb schedule
database second, the credit-costing OpenSky lookup last - but
nothing downstream could prove it. The poller state file
carried one fixed route-source label for the whole chain, and
that label was never updated when the primary source changed.
Two separate reviews of the running system read the label,
concluded the primary source was not wired at all, and were
wrong in a way the state file could not correct. A label that
cannot be checked against the data it describes is worse than
no label: it manufactures false findings.

The fix is provenance, kept end to end:

- Each source step in flights/routes.py now stamps the route
  it produced: {"origin": ..., "dest": ..., "source":
  "fr24" | "adsbdb" | "opensky" | None}. Unknown routes carry
  source None; nothing is ever attributed to a source that did
  not report it.
- The chain caches store the stamped route, and a cache hit
  returns the original source, never a generic "cache" - so a
  route resolved yesterday still names its source today.
  Caches written before this change have no stamp; those read
  back with source None, honestly unknown provenance.
- The poller state file gains route_sources_used (a count per
  source among the aircraft in that state) and a route_source
  summary that names the chain and the counts in that state.
  A review can now verify from the state file alone which
  source actually resolved the traffic in it.

Tests: three new chain tests pin the stamp for each source
and its survival through the cache; the full suite passes.
