# The honesty contract

Overhead is a display people glance at and trust. Its whole
value is that what it shows is what the feeds actually said.
These rules are not style guidance; they are the contract the
code is built to, named here so a builder can check any change
against them. AGENT_GUIDE.md ch. 10 carries the short binding
list; this file is the expanded version, with the enforcing code
named for each rule.

## 1. Never invent an aircraft position

The rule: a marker sits where a feed reported the aircraft, or
on the short glide the renderer computes from that report. An
aircraft with no position is not placed at all, and an aircraft
with no altitude is not drawn in the sector.

Where it is enforced:

- `src/flights/adsb.py` drops aircraft whose feed entry has no
  position, and sets `altitude_ft` to None when the feed says
  the aircraft is on the ground or reports no altitude. It is
  never estimated.
- `src/flights/sector.py`, `in_sector()`: an aircraft with a
  None altitude is outside the sector by definition. It is not
  drawn, not resolved, and not alerted on.
- `src/render/sky_map.py`, `_display_pos()`: between fixes, the
  drawn position is dead reckoning along the fix's own heading
  and ground speed, capped at `sector.dead_reckon_max_age_s`
  seconds of glide. Past `sector.fix_freshness_s` the marker
  draws hollow and dim, so an old position looks old.

The failure it prevents: a smooth, confident map of aircraft
that are not there, the classic flight-tracker lie where
interpolation quietly becomes fabrication.

## 2. Never invent a vehicle position

The rule: a train marker moves only along the track, between
two real reported fixes, in proportion to elapsed time. It
never extrapolates past the newest fix, never cuts across to a
guessed point, and never derives a position from the schedule.

Where it is enforced:

- `src/transit/interp.py`, `interpolate()`: the marker's
  position is the time fraction between the projections of two
  real fixes onto the route polyline. Both ends clamp. There is
  no code path that produces a point beyond either fix.
- `src/transit/providers/base.py`: a vehicle whose feed entry
  has no position is omitted from `vehicles()`, never placed at
  a guessed location.
- `src/transit/server.py`: each vehicle fix carries the previous
  fix for the same vehicle (`prev_lat`, `prev_lon`, `prev_t`)
  so the renderer always interpolates between two real reports.
  With no previous fix yet, the previous values repeat the
  current fix and interpolation is a no-op: the marker sits on
  the one real position it has.

The failure it prevents: a train gliding reassuringly along the
line on schedule-derived motion while the real train is held
two stations back.

## 3. Never guess a route

The rule: a route is shown only when a source reported it. An
unresolved aircraft flies with no route line, and the board
shows a callsign with no origin or destination rather than a
plausible pair of airports.

Where it is enforced:

- `src/flights/routes.py`, `RouteChain`: the chain asks, in
  order, its own caches, Flightradar24's live positions,
  adsbdb's schedule database, and OpenSky's per-airframe
  lookup, and stops at the first answer; every source failing
  means unknown. Probable tail numbers (`is_probable_tail()`
  in `src/flights/opensky.py`) are never resolved or cached;
  private registrations have no published route and looking
  them up wastes credits. The chain's callsign cache lasts 7
  days, its per-airframe cache 45 minutes, and a fully-unknown
  result is trusted for only 10 minutes so a transient failure
  is retried soon. The order is itself an honesty rule: the
  witnessed leg (FR24) outranks the scheduled leg (adsbdb),
  because a schedule table can name a different leg of the
  same flight number than the one overhead.
- `src/flights/opensky.py`, `RouteResolver`: the last step's
  own machinery, with the same caching discipline inside the
  OpenSky sources.
- The acceptance gate, `ESTIMATE_GATE_KM` (25 km) in
  `src/flights/opensky.py`: an estimated airport from the
  per-airframe endpoint is accepted only when that airport is
  within 25 km of the aircraft's actual reported position.
  Estimates failing the gate are discarded, not displayed.
- The credit floor, `feeds.opensky.min_credits_reserve`: when
  the known balance drops below the floor, the credit-costing
  step stops running. Routes get scarcer near the floor; they
  never get invented to compensate.
- `src/flights/airports.py`: an airport missing from the
  built-in table is shown by its code alone. The table never
  invents a name or a city.

The failure it prevents: the map announcing a flight to the
wrong city, stated with the same confidence as a real route,
which is worse than no route at all.

## 4. Never invent a departure time

The rule: a departure appears with a scheduled time, a realtime
prediction, or not at all. A scheduled-only time is visibly
marked as scheduled-only everywhere it appears.

Where it is enforced:

- `src/transit/providers/base.py`: a departure with neither a
  scheduled nor a predicted time is omitted entirely.
  `predicted` falls back to `scheduled` only with
  `realtime` set to False, so the display always knows which
  kind of time it is holding.
- `src/transit/providers/gtfsrt.py`: departures come only from
  trips the TripUpdates feed actually mentions. Stops marked
  SKIPPED and trips marked CANCELLED are omitted.
- `src/transit/providers/jsonapi.py`: predictions in the
  JSON:API dialect blend live rows with schedule rows; a row
  with no vehicle association and no live status is flagged
  `realtime` False. The heuristic is documented in the module,
  not hidden.
- `src/render/board.py`: a scheduled-only time is drawn with a
  "~" prefix and dimmed. It is never styled like a live
  prediction.

The failure it prevents: a rider leaving the house on a
"timetable" time the display dressed up as a live prediction,
for a train that is running twelve minutes late.

## 5. A down feed is shown as down

The rule: when a feed fails, every surface says so. Old data is
never silently presented as live, and an empty result caused by
failure is never dressed as an empty sky.

Where it is enforced:

- `src/flights/adsb.py`: a failed fetch is reported in the
  returned status dict with the error, never disguised as an
  empty aircraft list.
- `src/flights/poller.py`: on feed failure the state file is
  still written, with `feed_status.ok` false, the error text,
  an empty aircraft list, and `stale` true.
- `src/render/sky_map.py`: a state with `feed_status.ok` false
  draws a FEED DOWN band, naming the provider and the error,
  over the basemap.
- `src/render/matrix.py`: a down feed reduces to the single
  line `FEED DOWN`. An honestly empty sky reduces to
  `NO FLIGHTS` / `SKY CLEAR`. The two are never confused.
- `src/display/player.py`: a missing state file renders a
  WAITING FOR DATA frame, a missing basemap renders a BASEMAP
  MISSING frame, and a dead transit service renders a labelled
  board message. Labelled absence, every time.

The failure it prevents: a frozen, pretty, wrong map that the
household keeps trusting for an hour after the feed died.

## 6. Estimates are labelled estimates

The rule: anything derived rather than reported carries its
derivation on its face.

Where it is enforced:

- `src/flights/server.py`: the `flights_aircraft` tool returns
  the OpenSky per-airframe record labelled as an estimate; it
  is not merged into the live sector as if it were a fix.
- Dead reckoning (rule 1) is bounded by the freshness rules: a
  glided position whose fix is stale draws hollow, so the
  estimate's age is visible rather than smoothed away.
- Scheduled-only departures carry "~" (rule 4).
- The context block's runway configuration
  (`src/flights/context.py`, `derive_runway_config()`) is a
  wind-geometry heuristic over the configured runway table and
  carries `"derived": true` plus a confidence that degrades
  (calm or variable wind, a near-tie between flows, a heavy
  crosswind). It is presented as derived everywhere it appears;
  it is never the tower's actual configuration.

The failure it prevents: estimates quietly hardening into facts
as they pass from one component to the next.

## 7. Every layer degrades to absent, never to fabricated

The rule: when a layer's data is missing, the layer is not
drawn. There is no placeholder data anywhere in the kit.

Where it is enforced:

- `src/render/sky_map.py`: vessels draw only when the state
  carries a vessels list; finals draw only from configured
  thresholds; rail underlay draws only from a geometry file
  that exists.
- `src/display/player.py`: missing rail geometry yields an
  empty network, drawn as an empty network.
- Surface layers (`src/common/surface.py`) gate what a surface
  draws, and a surface that cannot show a layer legibly drops
  it by density rather than approximating it.

The failure it prevents: decorative filler, ships that are not
there, tracks that were never confirmed, presented as data.

## 8. The user's location and keys stay private

The rule: the config holds the user's home location, and that
is the user's business. Credentials exist only as environment
variable names.

Where it is enforced:

- `src/common/config.py`, `_scan_for_secrets()`: the loader
  walks the entire config and refuses credential-shaped values
  (bearer tokens, key prefixes, private key blocks). A config
  with a pasted secret does not load.
- `config.yaml` is git-ignored (see `.gitignore`); only the
  placeholder `config.example.yaml` is committed. The example
  coordinates in this repo are a rounded, fictional
  neighbourhood centroid, labelled fictional wherever they
  appear.
- `src/common/mcp_base.py`: the two services bind loopback and
  check a shared-secret header whose value comes from the
  environment. When no secret is set the server logs a loud
  warning rather than silently running open.

The failure it prevents: a home address or an API key leaving
the house inside a config file someone shared for debugging.

## 9. Alerts fire once per entry

The rule: an alert is an event, not a state. It fires when an
aircraft enters the sector matching a rule, and stays silent
while the aircraft remains.

Where it is enforced:

- `src/flights/sector.py`, `AlertTracker`: `check()` returns
  the matched reasons the first time a matching aircraft is
  seen, None while it stays inside, and fires again only after
  the aircraft leaves (the tracker is pruned to the active set
  each cycle) and re-enters.

The failure it prevents: an alert stream that trains the
household to ignore alerts, which is the same as having none.

## 10. Operator identity is registry fact, curated fact, or absent

The rule: a name on an aircraft comes from the user's own
curated operators file, from the FAA registry's registrant
record, or from the operator string the feed itself carried.
A role tag comes only from a curated pattern or the public
military hex block. Anything else is absent, drawn as absent.

Where it is enforced:

- `src/flights/enrich.py`, `Enricher.enrich()`: the resolution
  order is curated tail, hex block, curated name pattern,
  cleaned registry name, feed-carried operator string. The
  registry branch returns `role: None` by construction; only
  the pattern and hex-block branches can supply a role.
- The FAA's placeholder rows ("REGISTRATION PENDING", "SALE
  REPORTED", "CERTIFICATE IN PROCESS") resolve to None: a
  pending registration is not an identity.
- `src/flights/operators.example.json`: the shipped starting
  file's `by_tail` is empty and its patterns are generic
  functional words only. A `by_tail` entry is the user's own
  local knowledge, verified against the registry; the kit
  ships nobody's sightings as fact.

The failure it prevents: a confident wrong name on a
neighbour's aircraft, and role tags ("medevac", "police")
invented from nothing, which are claims about real people
flying real missions.
