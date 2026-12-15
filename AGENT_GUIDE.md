# Overhead: an agent guide

You are the builder. Your human wants a live display of the
planes and trains outside their own window, and they have handed
you this repository to build it with. This guide is the whole
job: interview the human, record their answers in one config
file, assemble the kit in a fixed order, and prove the result
with the acceptance checks in ch. 11.

## 0. How to use this guide

Roles. The human decides: where home is, what the window sees,
which feeds to use, which displays carry the result, and which
flights are worth an alert. You decide everything technical:
endpoints, file layout, scheduling, and how to verify. When a
choice is the human's, ask. When it is yours, make it and say
what you did.

Start by explaining, not by asking. Your human has not
necessarily read anything in this repo, and a string of setup
questions about sectors and feeds means nothing until they
know what the finished thing is. Before the ch. 1 interview,
explain the system in plain language, in roughly this shape,
adapted to what you already know about them:

- What it is: a display, on screens they already own, showing
  the aircraft in the slice of sky visible from their window
  and the trains on their local line, updating live. Not an
  app to check; a quiet piece of the room that is simply right
  when glanced at.
- What it shows: each aircraft with its callsign, type,
  altitude, and distance, and its route when a source actually
  reports one; trains moving along their real track between
  real GPS fixes; and a departure board for their stops.
- Alerts: they choose what is worth interrupting the calm for
  (a widebody passing, a helicopter, anything very low or very
  close), and each surface decides how an alert appears, from
  a band on the big map to a full-screen card on a small one.
- Surfaces: every display gets its own design. A landscape
  kitchen panel, a small portrait desk display, a shared-room
  TV, an e-ink frame, an LED ticker: same live moment, each
  composed for its size, orientation, and viewing distance,
  never one image squished onto all of them. A display in a
  shared room can hide personal detail like the home board.
- Honesty: the display never invents. An aircraft whose route
  is unknown is drawn without one; a train is never placed
  where no fix puts it; a feed that is down shows as down,
  not as an empty sky. This is a feature, and it is why the
  thing can be trusted at a glance.
- It is a framework, not an appliance: one layer pulls the
  data in and normalizes it, a second makes it available (a
  state file and two small query services), and a third turns
  it into visuals for whatever surface it lands on. Your
  human may only want the data layer, or may have a display
  this repo has never seen; both are normal. Ready-made
  surface modules for common hardware (a Pi-driven panel, an
  ESP32 LED matrix) live in `modules/`, and a new surface is
  a profile, and at most a small sink or module, never a
  rewrite.
- What it takes: a computer that stays on (a laptop, a mini
  PC, a Raspberry Pi class machine), an internet connection,
  and the displays themselves. The aircraft data comes from
  free community feeds; route data wants a free OpenSky
  account (ch. 2 explains, including what anonymous use can
  and cannot do now); the trains come from their local transit
  agency's own feed, which ch. 4 helps you find for their
  city. Nothing about their home leaves their machine: the
  config with their approximate location lives only there,
  and credentials are environment variable names, never
  values in files.

Then ask what caught their interest. Their answer tells you
which parts to linger on in the interview and which to take
at the defaults.

Sketch their version before you build it. Once the ch. 1, 4,
and 7 conversations have produced the raw material (where
they live and what the window sees, what their transit agency
publishes, and an inventory of the displays they actually
own and where those displays sit), stop and describe two or
three concrete versions of the finished system in a few
sentences each: which surface shows what, what the alerts
will feel like, what the board covers. Name the tradeoffs
plainly (a low-altitude alert rule near an airport fires
often; a shared-room TV gives up the personal board). Let
the human pick or amend a sketch. The picked sketch becomes
the target the config records and the ch. 11 acceptance
checks are judged against. Building before this sketch is
how a system ends up technically correct and not what anyone
wanted.

One decision at a time. Each chapter produces answers that land
in `config.yaml`, the single record of the design. Interview in
chapter order, confirm each chapter's output with the human
before moving on, and never guess a value the human has not
chosen. A guessed location, sector, or alert rule is not a
shortcut; it is a wrong system built confidently. Where the
human does not care, say so, take the default from
`config.example.yaml`, and note that you did.

Keep a build log. One plain file the human can read, appended as
you go: each decision, who made it, the config lines it
produced, and the verification output that proved it. The worked
example's `WALKTHROUGH.md` (in `examples/seattle-beacon-hill/`)
is the shape to imitate.

Work in order. Chapters 1 to 7 are design; nothing renders until
the answers exist. Chapter 8 is the build order and it is not
optional about sequence: config first, basemaps, one poll, the
services, geometry, one pushed frame per surface, then the
loops. Chapter 11's acceptance checks are part of the build,
not a polish step.

The honesty rules bind everything. Chapter 10 lists them and
`docs/honesty.md` gives the full contract. They are not a
chapter to reach at the end; they constrain every earlier
chapter. If a feed, a shortcut, or a design idea can only work
by inventing a position, a route, or a time, it does not work.
Drop it and say why.

A note on commands. Everything runs from the repo root with the
source tree on the path:

```
PYTHONPATH=src python3 -m flights.poller --config config.yaml --once
```

Dependencies are Python 3.12, Pillow, and PyYAML
(`pip install pillow pyyaml`). The GTFS-Realtime transit
provider adds one optional dependency
(`pip install gtfs-realtime-bindings`), needed only in ch. 4 if
your agency speaks that dialect.

## 1. Interview: the window and the sky

Goal: the `home` block of the config, and a plain-language
statement of the view that the human confirms.

### The location, at neighbourhood precision

Ask the human where home is, and take the answer at
neighbourhood precision: two or three decimal places of latitude
and longitude (roughly 100 m to 1 km) is all the kit needs or
wants. A rounded neighbourhood centroid is a perfectly good
home point; the sector is kilometres wide.

Rules for this value:

- Get it from the human. Never infer it from account data,
  photo metadata, IP geolocation, or anything else you can
  access. If the human wants to look it up, suggest they drop a
  pin on a map at the centre of their neighbourhood, not on
  their roof.
- It goes in `config.yaml`, which is git-ignored and stays on
  the human's machine. Say so; it is why the precision is safe.
- Also record `home.label` (the text drawn at the home marker;
  "HOME" is fine) and `home.timezone` (an IANA name such as
  "America/New_York"; transit schedules need it).

### What the window actually sees

Ask, and write down in plain language:

- Which direction do the main windows face? A compass point is
  enough ("south", "west-southwest"). This becomes the centre
  of the sector in ch. 1's next step and of the sector config.
- What is out there? A nearby airport, an approach or departure
  path, a rail corridor, a harbour, a motorway interchange,
  hills that hide the low sky? Each visible thing becomes a
  layer or a rule later; each invisible thing is clutter to
  exclude.
- How far can they identify an aircraft? Not "see a dot": read
  a livery, hear it, recognise the type. That distance sets the
  sector range.
- How high is worth watching? Aircraft they can actually see
  and hear, versus cruise overflights at 35,000 ft that cross
  silently. That sets the altitude ceiling.

### Turn the view into a sector

The sector is the slice of sky the human can see: a bearing
window, a maximum distance, and a maximum altitude
(`sector.bearing_deg`, `sector.max_distance_km`,
`sector.max_altitude_ft`). Bearings are compass degrees:
0 is north, 90 east, 180 south, 270 west.

Deriving the bearing window, three ways, in order of effort:

1. Window normal plus arc. The window faces a bearing (south
   is 180). A flat window sees roughly 60 degrees to each side
   before the wall cuts the view; a corner window or a balcony
   sees more. Start with the normal plus and minus 60, then
   adjust for what the human reports: a building blocking the
   left edge pulls the low end in, a clear view down a valley
   pushes one end out.
2. Landmark bearings. Pick landmarks the human can see and
   whose positions are known on a map (the airport, a hill, a
   bridge). The bearing from home to each landmark is computable
   from the two coordinates. The window's edges sit a little
   beyond the outermost landmarks the human can actually see
   from the window.
3. The sun path. Sunrise and sunset bearings swing between
   their solstice extremes (in mid-latitudes, roughly 60
   degrees of swing through the year). If the human's reports
   are all in terms of the sun ("the evening sun comes straight
   in"), the sunset bearing at the current date anchors the
   west end of the view.

Sanity checks before you write it down:

- `sector.fetch_radius_nm` must cover `max_distance_km`
  (1 nm is 1.852 km). The config loader refuses a fetch radius
  smaller than the sector, because the feed would be asked for
  a smaller circle than the filter expects. The default 20 nm
  (37 km) covers a 30 km sector.
- A window wider than about 240 degrees is a claim the human
  lives in a lighthouse. Re-ask.
- The altitude ceiling is a seeing tool, not a data limit:
  8,000 to 10,000 ft suits most homes near an airport's flows;
  a rural home under a cruise airway may want it higher or the
  window narrower.

Worked example (fictional): a south-facing window. Normal 180,
arc 130 to 250 after the human reports a neighbouring tower
blocking the southeast and a clear run southwest toward the
harbour. Range 25 km ("past that the arrivals are just dots"),
ceiling 8,000 ft. That is the fictional example's sector in
`examples/seattle-beacon-hill/config.yaml`; yours comes from
your human's window, not from the example.

Output of this chapter, confirmed by the human: the `home`
block, the `sector` block, and one paragraph in the build log
describing the view in plain language.

## 2. Choose data feeds

Goal: the `feeds` block. Positions from an ADS-B source, routes
from OpenSky, optionally more. Read `docs/feeds-and-terms.md`
alongside this chapter; it is the per-feed checklist.

### ADS-B positions: pick a primary

Three community networks expose the same readsb-shaped JSON and
the kit speaks to all three (`src/flights/adsb.py`):

| Provider | Config value | Notes |
| --- | --- | --- |
| adsb.fi | `adsb.fi` | The default. Dense coverage in most populated areas. Keyless. |
| adsb.lol | `adsb.lol` | A second independent network. Keyless. |
| airplanes.live | `airplanes.live` | A third network, now key-required: its point API answers HTTP 403 ("Missing or invalid API key") without a key, verified live in December 2026. See the warning below before choosing it. |
| Your own receiver | `local` | readsb or dump1090 JSON on your LAN. |

A warning about airplanes.live: the current adapter sends no
API key (there is no key field for it in the config), so as
shipped, choosing it gets you a 403 and an honestly reported
down feed. Treat it as unavailable until key support is wired
into `src/flights/adsb.py`, and pick between adsb.fi, adsb.lol,
and a local receiver for a working build today. Provider
policies move; re-check this one live when you build, the way
ch. 2's terms step requires for every feed.

How to choose: query each working candidate for the human's
location (the endpoints are in `docs/feeds-and-terms.md`) at
the same moment and compare what is actually flying in the
sector.
Community coverage is receiver geography, not marketing: the
best feed is the one that sees your human's sky. Pick the
strongest as primary and note the runner-up in the build log;
switching later is one config line.

Etiquette, non-negotiable: the community terms ask for at most
one request per second. The adapter enforces a one-per-second
throttle in code, and the default cadence (a poll every 30 s,
or two polls 30 s apart once a minute under cron) is far below
it. Never raise the poll rate to make the display feel live;
dead reckoning between fixes (ch. 10) exists so a polite
cadence still looks smooth.

The local receiver option deserves a real pitch: it is the
most reliable feed (no third party's uptime), the most private
(no one sees your queries), and it sees exactly the sky its
antenna sees. If the human is technical or the community
coverage is thin, recommend it. If a community feed already
sees the sector well, it is an upgrade for later, not a
requirement for today.

### OpenSky: routes, and the credit budget

OpenSky supplies routes, not positions, and in the chain
(ch. 3) it is the last resort: the only step that spends a
budget, behind FR24's live positions and the free adsbdb
database. Set `feeds.opensky.mode` to `anonymous` to start. Registering a
free account and switching to `authenticated` (OAuth2 client
credentials, stored only in the environment variables named by
`client_id_env` and `client_secret_env`) raises the daily
credit budget from about 400 to about 4,000. Registration: an
account at the OpenSky Network site, then client credentials
from the account page; the human creates the account (it is
their name on it), you wire the variables.

The route reality, verified in December 2026 and worth
knowing before you promise anyone routes:

- OpenSky used to offer a free `/api/routes` lookup. It has
  been removed (the endpoint answers 404). The resolver still
  tries it once and latches it off on the first 404, in case a
  mirror or an older deployment answers, but on the public API
  it is gone.
- The remaining route source is the per-airframe lookup
  (`/api/flights/aircraft`), and flight history is
  authenticated-only: anonymous requests get 403. So anonymous
  mode means OpenSky itself contributes no routes; the chain's
  earlier steps (FR24 if enabled, adsbdb) still answer, and
  what none of them knows draws as "route unknown" rather than
  a guess.
- With a free authenticated account, credits are spent by the
  per-airframe lookup. A resolved callsign is cached for 7
  days, so scheduled traffic, the bulk of any sky, costs
  credits only on first sight; per-airframe results cache for
  45 minutes.
- `min_credits_reserve` (default 40) is a floor: when the known
  balance falls below it, the credit-costing step stops, so the
  budget never hits zero mid-day; routes simply get scarcer.

Estimate your human's spend: a quiet rural sky resolves a
handful of new callsigns a day and the authenticated budget is
plenty. A home under a busy approach path sees dozens of
distinct airframes an hour; watch `data/credits.json` for a
week (ch. 9) and let the numbers, not optimism, say whether the
budget holds. The fictional example runs anonymous OpenSky,
and its walkthrough predates the adsbdb step: with adsbdb in
the chain, an anonymous build still resolves most scheduled
airline routes for free, and OpenSky's credits are spent only
on what the first two sources could not answer.

### adsbdb: the free schedule database

Between FR24 and OpenSky sits adsbdb.com, a free, keyless
community database that maps an airline callsign to the route
that flight number serves. It needs no account and no key;
`feeds.adsbdb.enabled` (default true) is the whole setup. Its
limit is its shape: it is a schedule table, so for a flight
number that serves several legs it can name a different leg
than the one overhead. That is a documented failure mode, not
a suspicion, and it is exactly why the chain asks FR24's live
observation first and adsbdb second (ch. 3). Treat an adsbdb
answer as a good answer, not a witnessed one.

### Optional feeds: FR24 and AIS

Flightradar24, on a paid API tier with the human's own token,
is the chain's first route source when enabled: it reports the
leg each aircraft is actually flying, observed live. The
client ships in this version (`src/flights/fr24.py`); setup is
`feeds.fr24.enabled: true` plus the token in the environment
variable named by `feeds.fr24.token_env`. Present it as an
upgrade with a real benefit, never a requirement: the base
system runs on adsbdb plus OpenSky, and the worked example
deliberately runs without it.

Two endpoint facts about FR24, both verified live in
December 2026 and both easy to get wrong:

- The API base is `https://fr24api.flightradar24.com/api`,
  NOT `/api/v1`. The positions endpoint is
  `/live/flight-positions/full` under that base.
- The FR24 edge rejects non-browser user agents with a fake
  maintenance page (HTTP 403). The client sends a browser
  User-Agent; if you ever hand-roll a call and get a
  maintenance page, that is the cause, not an outage.

One call returns every aircraft in a bounding box around the
sector with its origin and destination, so the client caches
the sector answer to a file for four minutes and matches by
Mode S hex. FR24's per-flight lookups take commercial flight
numbers, not the ATC callsigns ADS-B carries; hex is the only
honest join key, and the client uses nothing else.

AIS ship positions follow the same pattern for homes near a
harbour: the config reserves `feeds.ais` and the sky renderer
draws a `vessels` layer whenever the state file carries
vessels, but no AIS client ships in this version. Wire one
only if the human can actually see water traffic.

### Terms and attribution

Before the system relies on any feed, check that feed's
current terms for the human's area and use, with the human.
Terms and endpoints move; `docs/feeds-and-terms.md` has a
"Last checked" line per feed for you to date as you check.
Credit OpenStreetMap on the basemap (the builder draws the
credit onto the map image itself; do not strip it), and follow
each feed's attribution asks from the same doc.

Output of this chapter: the `feeds` block, dated "Last
checked" lines in `docs/feeds-and-terms.md` for every feed in
use, and the runner-up ADS-B provider noted in the build log.

## 3. Routes and honesty

Goal: the human understands what a route on their display
means, and you understand the chain that produces it, before
any route is drawn. This chapter governs the `feeds` choices
from ch. 2 and the `enrichment` block, and sets expectations
the acceptance checks in ch. 11 will test.

### The resolution chain

For each aircraft in the sector, the poller asks the chain in
`src/flights/routes.py` for a route. The order is the order
the evidence supports, cheapest trustworthy answer first:

1. Probable tail numbers are skipped entirely. A callsign that
   looks like a private registration (the heuristic lives in
   `is_probable_tail()` in `src/flights/opensky.py`) has no
   published route; it is never looked up and never cached.
   The aircraft still draws, with no route.
2. The chain's own caches (`data/route_cache.json`): a
   callsign cache (7 days; airline flight numbers repeat
   daily, which is what makes every budget below stretch) and
   a per-hex cache (45 minutes; a fully-unknown result is
   trusted for only 10 minutes, so a transient failure is
   retried soon instead of freezing a sky unknown).
3. Flightradar24 live positions (`src/flights/fr24.py`), when
   enabled with the human's own token: the leg actually being
   flown, observed live, for the whole sector in one call
   cached for four minutes. First among network sources
   because the one documented failure of the next source was
   naming the wrong leg of a multi-leg flight number.
4. adsbdb (`src/flights/adsbdb.py`): free, keyless,
   schedule-shaped. Costs nothing; can be wrong about which
   leg is flying, which is why it is not first.
5. OpenSky (`src/flights/opensky.py`), the credit-costing
   per-airframe lookup with its own caches, its 25 km
   acceptance gate (next section), and the
   `min_credits_reserve` floor. Last because it is the only
   step that spends a budget. Inside that step, the resolver
   first tries `/api/routes?callsign=`, which cost no credits
   where it existed; OpenSky removed it (404, verified
   December 2026), and the resolver latches it off on the
   first 404 rather than re-asking.

### The 25 km gate

Step 5 returns estimated airports: where OpenSky believes the
airframe's most recent flight began and ended. Estimates can
be stale or belong to a different leg. The resolver therefore
accepts an estimated route only when the estimate is anchored
near the aircraft: the estimated departure or arrival airport
must be within 25 km of the aircraft's actual reported
position (`ESTIMATE_GATE_KM` in `src/flights/opensky.py`,
checked against the coordinates in `src/flights/airports.py`,
or the feed's own estimated distance for airports outside that
table). An estimate that fails the gate is discarded. Not
drawn with a caveat, not averaged in: discarded.

### What "route unknown" means

It means exactly what it says, and the display treats it as a
first-class answer:

- The aircraft draws with its callsign, type, altitude, and
  distance, and no route line.
- The board lists it with no origin or destination.
- Nothing fills the gap from schedules, flight-plan guesses,
  or the direction the nose points. An aircraft flying north
  is flying north; claiming it is bound for the city that lies
  north is a guess wearing a route's clothing.

Tell the human this plainly during the interview, because it
is the moment the kit's character lands: unknowns stay
unknown, and that is why the knowns can be trusted. Expect the
unknown share to be high on day one (cold caches) and to fall
over the first week as the callsign cache warms.

### Airport names

Route data arrives as bare codes. `src/flights/airports.py`
holds a small built-in table of major airports (code, name,
city, coordinates). Behind it, `src/flights/airport_index.py`
carries a generated index of some 28,000 codes from the
OurAirports dataset (public domain; rebuild with
`scripts/build_airport_index.py`), consulted for display
names only: the municipality is the place name, with a
trimmed-airport-name fallback. `opensky.airport_ref` reads the
table first, then the index. An airport in neither shows by
its code alone; no name is invented for it. The table's
coordinates are the only ones the resolver's sanity gate
trusts; extend the table locally (real name, real
coordinates, noted in the build log) when the human's sky
depends on an airport's position, and use the index's
`OVERRIDES` map, sparingly and with a noted reason, when the
dataset's municipality is a district or parish rather than
the place everyone names.

### Operator identity

A route says where an aircraft is going; identity says whose
it is. The poller enriches every aircraft with
`operator_display` and `operator_role` via
`src/flights/enrich.py`, resolved in this order:

1. The human's curated operators file
   (`data/operators.json`; start from
   `src/flights/operators.example.json`): an exact tail entry
   wins over everything.
2. The US military hex block (AE...), which earns a generic
   military label. The block is public knowledge; no specific
   unit is ever claimed.
3. Curated patterns over the registrant name: substrings like
   LIFE FLIGHT or STATE POLICE that name what an operator
   does. A pattern may supply the role, and occasionally a
   cleaned-up display name.
4. A local index of the FAA aircraft registry: the registrant
   name, cleaned of corporate suffixes. Build it with
   `scripts/refresh_faa_registry.sh`, which downloads the
   FAA's free releasable database and builds
   `data/faa_index.db` (weekly refresh is plenty; the script
   validates the download and keeps the old index on any
   failure). US-only, because that is the registry that
   publishes registrant names.
5. The operator string the ADS-B feed itself carried for the
   airframe, when it carried one.

Two honesty rules ride on this. A role is only ever returned
when a curated pattern or the hex block supplies one; a bare
registry name never acquires an invented role. And the FAA's
placeholder rows ("REGISTRATION PENDING", "SALE REPORTED")
carry no identity and resolve to nothing. When nothing is
known, both fields are null and the chip's second line falls
back to the numbers (ch. 7).

The `by_tail` list is the human's own local knowledge, and it
must stay that way: an entry is a tail they see over their own
window, looked up once in the registry and verified. The
shipped example file's `by_tail` is empty on purpose, and its
patterns are generic functional words only. Never import
another user's tail list and call it verified; a wrong name on
a neighbour's aircraft is exactly the kind of confident error
this kit exists to avoid.

Output of this chapter: no config beyond the `enrichment`
block defaults, but one build-log paragraph the human has
heard and accepted: routes are reported, gated, or unknown,
and unknown is a valid answer.

## 4. Transit in your city

Goal: the `transit` block, the cached rail geometry, and a
departure board for the human's stops. Transit is the chapter
where cities differ most; the kit's answer is two provider
dialects behind one interface (`src/transit/providers/base.py`),
so your job is finding which dialect your human's agency
speaks.

### Find the agency's API

Start at the agency's developer page, then the public feed
registries (the Mobility Database and Transitland both catalogue
GTFS and GTFS-Realtime feeds by agency). You are looking for
one of two shapes:

1. A JSON:API-style predictions API (the `jsonapi` provider,
   modelled on the MBTA v3 dialect: resources with type, id,
   attributes and relationships, related records sideloaded
   under `included`, `filter[...]` query parameters). Point
   `transit.base_url` at it. If the agency needs a key, it
   lives only in the environment variable named by
   `transit.api_key_env` and travels in the header named by
   `transit.api_key_header`. Many agencies are keyless at low
   rates.
2. GTFS-Realtime (the `gtfsrt` provider): a static GTFS zip
   (`transit.gtfs_static_url`) plus TripUpdates and
   VehiclePositions protobuf feeds
   (`transit.gtfsrt_trip_updates_url`,
   `transit.gtfsrt_vehicle_positions_url`). This is the one
   place the kit takes an extra dependency:
   `pip install gtfs-realtime-bindings`.

If the agency offers neither, say so honestly and stop: with
static GTFS alone there are no live positions and no live
predictions, and the kit will not fake them. The human can run
the sky alone, or wait for their agency. Do not paper over a
missing feed.

One coverage honesty note for GTFS-Realtime: the provider
builds departures only from trips the TripUpdates feed actually
mentions. A feed that publishes only deviations produces a thin
board. That thinness is information about the feed, not a bug
to fix with invented rows.

### Routes, corridor stations, and the branch trap

With the human, pick:

- `transit.routes`: the route ids of the line or lines the
  human can see or would ride. These get drawn and tracked.
- `transit.stops`: the departure board's stops, as
  `{id, label}` pairs. The label is the human's name for the
  stop ("Beacon Hill", "the station at the corner"), because
  the board is read by the household, not by the agency.

Then hunt the branch trap. Lines fork: a route's shapes often
include sibling branches that share a trunk, and drawing them
all makes the map claim track the human cannot see and puts
markers on branches no watched train will take. The kit's
answer is the corridor rule, implemented in
`src/transit/geometry.py`:

- `transit.corridor_stations` names the stations along the
  stretch that matters (the corridor the human watches).
- When corridor stations are configured, a shape polyline is
  kept only if it passes within 300 m of at least two of them.
  One station can sit on the shared trunk; two in a row pin
  the shape to the corridor. Branches fail the test and drop
  out.
- `transit.exclude_stations` is the manual override for a
  station the corridor rule still lets through, typically a
  sibling branch's stop that happens to sit near the trunk.

How to identify the pieces in a new city: pull the route's
shapes and station list from the feed, plot or list the branch
points (stations where shapes diverge), and walk the list with
the human: "your station, the next two toward downtown, the
one past the junction" is a typical corridor answer. Verify
against the live feed, not against a third-party map's
summary.

### Build the geometry

```
PYTHONPATH=src python3 -m transit.geometry --config config.yaml
```

This fetches shapes and station positions once and writes
`data/rail_geometry.json`, which the renderer reads per frame
instead of re-asking the feed. Re-run it when the agency
changes its shapes. Check the output: the kept polylines
should trace the corridor the human described, with the
branches gone. If a branch survives, the fix is corridor
stations or the exclude list, never hand-editing the JSON.

Output of this chapter: the `transit` block, a built
`data/rail_geometry.json` the human has eyeballed, and the
branch check recorded in the build log.

## 5. Airports and finals

Goal: the `airports` block. Two small decisions with outsized
visual effect.

### The home airport

`airports.home_airport` is the ICAO code of the airport the
human's sky belongs to (the fictional example uses KSEA). The
sky renderer colours by it: an aircraft whose resolved route
ends at the home airport draws in the arrival colour, one
whose route starts there in the departure colour, everything
else in the neutral colour. It is a reading aid, not a data
claim; the colour follows the resolved route, and an aircraft
with an unknown route gets the neutral colour like any other
overflight.

Pick the airport whose flows dominate the window. If two
airports genuinely share the sky, pick the one the human
watches and accept that the other's traffic reads as
overflights; there is one home airport field, deliberately.

### Finals

`airports.finals` is an optional list of runway approach
lines, each `{threshold: [lat, lon], bearing_deg, label}`: the
runway threshold's coordinates, the bearing an aircraft flies
toward it, and a short label. The renderer draws each final as
a line extending back from the threshold, so arrivals line up
visibly along it.

Add finals only for runways whose approaches the human can
actually see; a final for a runway around the back of the
airport is clutter with a legend. Finding the numbers:
threshold coordinates come from the airport's published data
or from the runway ends visible in OpenStreetMap; the bearing
is the runway's heading (runway 16R is flown on about 160
degrees; the exact magnetic heading is published with the
airport data). If you cannot source a threshold properly,
leave the final out. A missing line is honest; a misplaced one
teaches the eye a wrong approach.

### The runway table and the context block

`airports.runways` is the home airport's runway ends, one
entry per end: `{end: "16R", heading_deg: 160, length_ft:
8500}`. It feeds the sky context block the poller writes
into `state.json` beside the aircraft (`src/flights/context.py`):
the airport's current weather (METAR/TAF from
aviationweather.gov), a runway configuration derived from the
wind, the FAA's NAS delay-program status for the airport, and
active National Weather Service alerts for the home point.
For the fictional example's KSEA, the table would list 16L,
16C, 16R, 34L, 34C, 34R with their published headings and
lengths; source yours the same way as the finals above, from
the airport's published data.

The runway configuration deserves its label: it is a
wind-geometry heuristic over this table (rank every end by
headwind, group the winners into a flow, longest ends first),
and the block carries `"derived": true` everywhere it appears.
It is never the tower's actual configuration: real towers also
run noise-abatement and traffic-driven configurations no wind
rule can see. Confidence degrades honestly (calm or variable
wind, a near-tie between flows, or a heavy crosswind all lower
it), and with no runway table configured the block says so
instead of guessing. Each source in the block names itself and
its fetch time; a failed refresh serves the last good cache
marked stale, and a dead source never breaks the poll. The
`context` block in the config can override which station,
NAS airport, and alerts point are used; the defaults derive
all three from `airports.home_airport` and home.

Output of this chapter: `airports.home_airport` set, either a
short `finals` list the human recognises or an empty one, on
purpose, and either a `runways` table sourced from published
data or an empty one, also on purpose.

## 6. Alerts

Goal: the `alerts` block. Which flights interrupt the
household's attention, and how. The rules are evaluated by
`AlertTracker` in `src/flights/sector.py`, fed by the poller
for aircraft inside the sector.

### The four rules, with their tradeoffs

- `widebody` (true/false): alert on widebody types (the list
  is `WIDEBODY_TYPES` in `src/flights/aircraft_types.py`).
  Widebodies are infrequent and impressive in most skies; near
  a cargo hub they are neither. Quiet in a typical suburb,
  chatty under a freight corridor.
- `helicopters` (true/false): alert on helicopters, by ADS-B
  emitter category or by type code. Near a hospital helipad or
  a news-helicopter base this fires daily; elsewhere it is a
  rare treat.
- `within_km` (a distance, or null to disable): alert on
  anything that comes this close, whatever it is. The quiet,
  personal rule: it fires only for aircraft practically over
  the house. Set it small (1 to 3 km) or disable it.
- `below_ft` (an altitude, or null to disable): alert on
  anything at or below this altitude in the sector. This is
  the rule that pops: near an airport, every arrival descends
  through any plausible threshold, so a low `below_ft` rule
  turns the display into an arrival announcer. Some humans
  want exactly that. Most, warned, pick a low threshold
  (2,000 to 2,500 ft) or disable the rule. Have this
  conversation explicitly; do not ship a default silently.

Combinations are OR: matching any enabled rule alerts. The
fictional example runs widebody plus helicopters plus below
2,500 ft, and deliberately leaves `within_km` off: the
building is not under a low path, so the rule would never
fire, and a rule that never fires is dead config. Your human's
combination comes from their window, not from the example.

### One alert per entry

Alerts are edge-triggered. An alert fires once when an
aircraft enters the sector matching a rule, stays silent while
the aircraft remains, and can fire again only after the
aircraft leaves and re-enters. There is no alert stream and no
repeat nagging; a system that cries continuously gets ignored,
which is the same as having no alerts. What each surface does
with an alert (a band on the map, a card, a full-screen page,
nothing) is per-surface design, set in ch. 7.

Output of this chapter: the `alerts` block, with the
`below_ft` tradeoff explicitly discussed and the human's
reasoning in the build log.

## 7. Choose and design for your surfaces

Goal: one profile per physical display in the `surfaces`
list. This is the chapter the kit is named for. The data layer
is shared; the design is per surface. A surface profile is a
designed composition for one piece of glass, not a scaled copy
of another surface's frame.

Two references before you design anything. `examples/surfaces/`
defines four profiles spanning the range the schema covers
(a full-colour 7-inch map panel, a small portrait companion
driven by a Pi-class board, a single-colour LED matrix
that cannot draw a map at all, and a whole-machine kiosk
display on a 15-inch panel) and explains the framework
thinking behind them: data in, data available, visuals out
for whatever the surface happens to be. And `modules/` holds
ready-made receiver modules for common hardware (a Pi image
viewer implementing the HTTP display contract, an ESP32 LED
matrix driver consuming the text lines, a kiosk module that
makes one machine be nothing but the map), so a surface that
matches one of those is wiring, not development. Design for
the displays your human actually has; these are shapes to
copy, not a shopping list.

### Inventory the actual displays

For every screen the human might give this system, record:
native resolution in pixels, orientation as mounted, colour
capability, the room it lives in, viewing distance, who else
sees it, and what drives it (a computer, a small pushed-frame
device, a file watched by something else). Include screens
they already own and any they are considering; a surface they
do not have does not get a profile.

Then, for each real display, write its profile. The full field
table (from `src/common/surface.py`; defaults apply when a
field is omitted):

| Field | Values | Default | What it decides |
| --- | --- | --- | --- |
| `name` | any unique string | required | The surface's identity: basemap files, frame files, and show requests all use it. |
| `width_px`, `height_px` | integers | required | The exact pixel size every frame for this surface is rendered at. |
| `orientation` | `landscape`, `portrait` | derived from dimensions | Must agree with the dimensions; the validator refuses a mismatch. |
| `color` | `full`, `mono-blue`, `mono`, `eink-grey` | `full` | How the palette maps for this glass. |
| `role` | `primary-map`, `companion`, `ambient`, `shared` | `companion` | What the surface is for: the map, the board, the ticker, or the shared room. |
| `viewing_distance_m` | number | 1.0 | Drives type sizes and how much detail is honest at that distance. |
| `min_type_px` | integer | 10 | The type floor. Text never renders smaller; labels drop instead. |
| `shared_room` | true/false | false | Applies the shared-room reduction. Role `shared` forces it on. |
| `layers` | list of `aircraft`, `rail`, `vessels`, `finals`, `rings` | `[aircraft, rail]` | Which layers this surface draws. |
| `density` | `full`, `reduced`, `minimal`, `codes-only` | `full` | The reduction preset: label budget and chip verbosity (table below). |
| `max_labels` | integer | from density | Override of the density's label budget. |
| `alerts` | `map`, `card`, `page`, `none` | `card` | What an alert does on this surface. |
| `frame` | `{home_pixel, metres_per_pixel, center}` | from `view` defaults | This surface's own framing of the sky and the corridor. |
| `sink` | `{type, ...}` | file at `frames/<name>.png` | Delivery: `file`, `http`, or `textfile` (docs/display-targets.md). |

Density presets (explicit `max_labels` always wins):

| Density | Max labels | Chip lines | Reads as |
| --- | --- | --- | --- |
| `full` | 12 | 3 | Callsign and type, route, altitude and distance. The fullest map. |
| `reduced` | 5 | 2 | Callsign and type, route. A tighter, quieter map. |
| `minimal` | 2 | 1 | Callsign and type only, nearest two. Board-like restraint on a map. |
| `codes-only` | 0 | 0 | Bare callsign tags at markers, no chip boxes. For tickers and the smallest glass. |

### The design principles

Orientation is designed, never rotated. A portrait panel gets
its own framing (its own `frame.home_pixel` and
`frame.metres_per_pixel`, usually a tighter scale centred
differently) and its own composition. The validator refuses a
profile whose orientation disagrees with its dimensions, and
the player never rotates a frame to fit a device; if a device
reports a different size, the player logs a warning and keeps
rendering at the profile size. If a panel gets remounted the
other way up, it gets a second profile.

Labels drop; type never shrinks. Every renderer passes sizes
through the surface's floor (`Surface.font_floor`). When a
frame cannot fit the labels at legal sizes, the density's
budget decides which aircraft keep labels (nearest first) and
the rest fly as bare markers. A frame with tiny unreadable
text is a failed design, not a dense one.

Walk the degradation ladder with the human. For each surface,
agree where it sits: full map, reduced map, minimal map,
codes-only, or (for a board-first display) the departure board
instead of a map at all. Record what the surface drops to get
there: layers first (rings and finals go before aircraft do),
then chip lines, then label count. The fictional example: the
kitchen panel sits at full (all layers, 3-line chips, alerts
on the map); the desk panel sits at reduced (aircraft and rail
only, 5 labels, 2-line chips, alerts as a card) at a tighter
95 m/px framing. Same sky, two designs.

Colour modes are hardware honesty. `full` is the designed
scheme. `mono-blue` maps every colour onto a single-hue blue
ramp by luminance, which is all a blue LED matrix can show.
`mono` maps to greys. `eink-grey` flips to a light scheme and
quantises to four grey levels, what e-ink actually reproduces.
Pick the mode the glass can honour; a full-colour frame sent
to a blue matrix is a lie about what the device shows.

Roles and the shared-room reduction. `primary-map` surfaces
run the sky/rail arbitration (sky while there is traffic, rail
when the sky is empty, per `display.sky_priority_over_rail`).
`companion` surfaces show the departure board. `ambient`
surfaces get the text reduction. `shared` surfaces are seen by
other people, so the reduction applies: the sky shows live
traffic with a generic home marker, and the board drops the
household's own stop labels, showing routes and times without
naming the stop outside your door. If a display hangs where
guests see it, it is shared, whatever its size.

Alert behaviour is per surface. `map`: the sky renderer draws
an alert band and the player pushes promptly. `card`: the
alert card replaces the frame for 20 s. `page`: the card goes
to the sink's alert channel for 45 s and preempts any view
(on a sink without an alert channel, it falls back to a frame
push). `none`: this surface never reacts. A desk display the
human works at usually wants `card` or `none`; the kitchen map
can take `map`; a hallway panel can take `page`.

The kiosk class: a screen that is only a screen. Sometimes the
human has a computer and a monitor whose whole job could be
the map: a spare mini PC, a 15-inch panel in a shared room.
For that display, do not design a receiver inside an operating
system's normal life; take the machine over. The profile is
`shared` with `alerts: none` and a file sink, and
`modules/kiosk-display/` supplies the rest: a read-only map
server that publishes the frame file (two routes, nothing
else) and a display session that is one kiosk browser and
nothing else, no desktop, no cards, no notifications. It
renders on the normal cadence whether or not anything is
alerting, because ambient furniture that only lights up for
alerts is a billboard, not a window. The one design warning
is the player's standing one, sharper here: the browser fills
the viewport with the frame, so a profile that disagrees with
the panel's real pixels shows a stretched map, not an error.
Match the profile to the glass exactly.

### Chip icons, and pushing cards to screens you do not draw

A chip's second line is the route when one resolved, else the
operator identity from ch. 3, else the altitude/distance line.
A chip may also carry one small icon at its right edge
(`src/render/type_icons.py`, `display.type_icons`, default
on). The precedence is deliberate: a carrier logo when the
human has supplied one, else the aircraft-type silhouette from
the set that ships with the kit (`src/render/type-icons/`:
eleven category silhouettes plus the designator mapping). The
kit ships NO airline logos: they are the carriers' trademarks.
If the human has marks they are entitled to use, one PNG per
carrier named by its 3-letter ICAO code in `display.logos_dir`
(or `data/logos/`), and the renderer finds them by callsign
prefix. The silhouettes are tinted with the chip's ink colour,
so they read on dark and light glass alike. Anything missing
degrades to the text chip, silently: decoration never blocks
data.

Some screens are not yours to draw on at all: a TV interface,
a shared wall display, a voice-assistant screen. For those,
the integration is a card: a small fixed-shape object the
receiver renders in its own style. `src/display/cards.py`
defines the kit's card contract (id, type, kicker, title, up
to six short body lines, the surface names it is for, a ttl),
builds the sky card from the poller state when alerts fire,
and posts it over HTTP to a receiver the human runs, at the
endpoint in `display.cards`. The kit ships no receiver and no
vendor transport, on purpose: the receiving service is the
human's own (a small endpoint on a media box, a
home-automation webhook), and its address and any shared
secret come from config and the environment, never from code.
A card re-posts on an interval shorter than its ttl while
alerts persist; when the sky goes quiet the posts stop and
the last card expires at the receiver on its own.
`docs/display-targets.md` carries the contract in full.

The big surface can also carry the info panel: the layer
`info-panel` on a profile of at least 1100x550 (below that it
crowds the map it annotates; do not shrink it to fit). The
panel spotlights the cool aircraft in rotation - a blurb
composed deterministically from the dossier facts in
`src/flights/blurbs.py`, never from a model's imagination -
and falls back to the ch. 5 context block when the sky is
quiet. Two rules are not negotiable: an individually owned
aircraft's owner is never named on the panel (the registry
privacy rule fires in the dossier, before composition), and
the optional LLM polish (`display.polish`, off by default)
only ever rewrites a complete draft, through the validator
that checks every number, name, and role word against the
facts. Tier-2 operator stories (`enrichment.stories_file`)
are the human's own offline research with provenance, served
only when verified and fresh; do not write stories you have
not researched, and do not copy another sky's file and call
it verified.

Resolution is native or it is wrong: a surface renders at
exactly its pixel size, its type and icon tiles scale with
the frame, and its basemap is built at its size. Never
produce a small frame and let the display upscale it. The
theme is part of the surface's design too: `display.theme`
pins `night` or `day`, or `auto` decides per frame from
home's sunrise/sunset and the freshness-guarded weather in
`src/render/themes.py`. The night scheme is the shipped
default; a shared-room screen in a bright room is the usual
case for `auto`.

Framing defaults: `view.sky` and `view.rail` in the config set
the house defaults (home pixel, metres per pixel, corridor
centre); each surface's `frame` overrides them. Home sits near
the edge opposite the view (a south-facing view puts home
top-centre, as in the example) so the frame is mostly sky the
human can see.

### The layered page: a living page instead of baked frames

Everything above assumes the baked-frame model: the renderer
draws a complete frame and a sink delivers it. A surface with
a real browser on it (a kiosk machine, a smart display, a
tablet) can instead serve the **layered page**
(`src/display/layered_server.py`, page in
`src/display/layered.html`, feed in
`src/display/layered_feed.py`): the basemap loads once, and
aircraft and trains move over it as generated top-down glyphs,
interpolated between real fixes by the page itself. It reads
the same state file and transit service the baked renderers
read - one state, two surfaces - so the two can disagree only
by a cycle, never by source.

What the page draws, and the rules it keeps:

- **Glyphs, not pins.** Targets are the generated top-down
  glyph library (`src/render/glyphs/`, manifest at
  `/glyphs.json`), rotated to heading. Trains wear their
  line's colour: `transit.line_styles` maps a route id (or
  line name) to a colour and a tinted glyph built by
  `src/render/build_line_glyphs.py` from a colour map like
  `examples/line-colors.example.json`. A line with no style
  keeps the neutral glyph and no colour; an unknown line never
  borrows one. Build your own lines' glyphs the same way -
  the shipped set is one agency's published colours, kept as
  the worked example.
- **Trains stay on their track.** A train's marker sits only
  at a reported fix or on its own line's polyline between the
  projections of two real fixes (the transit honesty rule,
  ch. 4, applied to the moving layer), and the drawn point
  snaps onto its own line's drawn track inside
  `display.layered.train_snap_m` metres. Past the newest fix
  a train holds; it never coasts off the track. Aircraft
  interpolate between fixes and may coast briefly along their
  reported heading, capped at one state cycle.
- **The ground is one geography, two grades.** The night
  ground is the same OpenStreetMap bake as the day, graded by
  `render/themes.py` - never a second tile source, so the
  overlays and the ground cannot disagree about where a
  street is. The bake itself is crop-and-resize against the
  shared projection, and `tests/test_basemap_alignment.py`
  pins that agreement end to end: a bake displaced from its
  projection metadata is the failure that test exists to
  catch.
- **Furniture matches the baked frame's.** The spotlight /
  context panel (ch. 7's panel, same blurbs payload), the
  next-train card, the context ticker and the legend all come
  from the same state, so a room running both renderers tells
  one story.

Run it with `python3 -m display.layered_server --config
config.yaml [--surface NAME]`; host and port come from
`services.layered` (default 127.0.0.1:8079). It is a home-LAN
page; do not expose it to the internet. A surface chooses the
layered page OR the baked player, not both - the layered page
is the better picture where a browser exists, and the baked
frames remain the only option for pushed and dumb displays.

Verification for this chapter: render the same live moment on
every surface (ch. 8 shows how) and put the frames side by
side in front of the human. A surface whose frame looks like a
squished or cropped version of another surface's frame fails
this chapter; redesign its framing and density until it looks
designed for its own glass.

Output of this chapter: the `surfaces` list, one profile per
real display, each with its ladder position and alert
behaviour recorded in the build log.

## 8. Build order

Goal: a running system, assembled in this order. Do not skip
ahead; each step's output is the next step's input, and the
order is what makes failures easy to localise. All commands run
from the repo root with `PYTHONPATH=src`.

1. Config first. Copy `config.example.yaml` to `config.yaml`
   and fill it in from ch. 1 to 7. No code edits: if you feel
   the urge to change code to fit the human, the config is
   missing a value or a chapter answer is wrong. Validate by
   loading it:

   ```
   PYTHONPATH=src python3 -c "from common.config import load_config; load_config('config.yaml'); print('config ok')"
   ```

   The loader checks the things that silently produce a wrong
   sky (a missing home, a fetch radius smaller than the sector)
   and refuses credential-shaped values anywhere in the file.

2. Secrets into the environment. OpenSky credentials, the
   FR24 token if FR24 is enabled, the transit API key if any,
   and the services' shared secret go into environment
   variables (the names are in the config: `client_id_env`,
   `client_secret_env`, `token_env`, `api_key_env`,
   `services.secret_env`). Never into the config, never into
   the build log. Generate the shared secret once
   (`openssl rand -hex 24` or your platform's equivalent) and
   use the same value for both services and the player.

3. Basemaps. Build the cached map for every surface and kind:

   ```
   PYTHONPATH=src python3 -m render.basemap --config config.yaml
   ```

   This is the only step that talks to OpenStreetMap's tile
   servers; it fetches once per surface frame and caches
   `data/basemap-<surface>-<kind>.png` plus its projection
   sidecar, with the attribution drawn onto the image. Re-run
   with `--force` when framing changes.

4. Registry index, then one poll. Build the local FAA
   registry index enrichment reads (ch. 3), and copy the
   example operators file into place:

   ```
   scripts/refresh_faa_registry.sh data
   cp src/flights/operators.example.json data/operators.json
   ```

   Both are optional at runtime (enrichment degrades to no
   identity without them), but identity is half the point of
   the display, so build them now. Then run the poller once
   and read the state:

   ```
   PYTHONPATH=src python3 -m flights.poller --config config.yaml --once
   ```

   Open `data/state.json`. You want `feed_status.ok` true and
   an aircraft list that matches the sky outside (ch. 11 makes
   this a formal check). If the list is empty at a busy hour,
   suspect coverage or the sector, in that order.

5. Geometry. If ch. 4 produced a transit design, build the
   rail geometry (see ch. 4 for the command) and confirm
   `data/rail_geometry.json` traces the corridor.

6. The two services. Start each in its own terminal for now:

   ```
   PYTHONPATH=src python3 -m flights.server --config config.yaml
   PYTHONPATH=src python3 -m transit.server --config config.yaml
   ```

   Each binds its loopback port from `services` in the config
   and answers `GET /health`. Tool calls go to `POST /mcp` with
   the `X-Origin-Secret` header carrying the shared secret.
   Sanity: ask the flights service for `flights_sector` and
   the transit service for `transit_board`; both should answer
   with live-shaped data, not errors.

7. One frame per surface. With the services running:

   ```
   PYTHONPATH=src python3 -m display.player --config config.yaml --once
   ```

   Every surface gets exactly one frame at exactly its profile
   size, pushed to its sink. For file sinks, open the PNGs and
   do the ch. 7 side-by-side check with the human now, while
   changing framing is still cheap.

8. A show request. Prove the on-demand path:

   ```
   PYTHONPATH=src python3 -m display.show --config config.yaml --surface <name> --view rail --seconds 120
   ```

   With the player running (step 9), the named surface shows
   the rail map for two minutes, then falls back to its normal
   arbitration. The request is a small expiring JSON file in
   the data dir; anything (a voice assistant, a phone shortcut,
   a wall button) can write one.

9. The loops. Now make it continuous:

   - Poller: either `--loop` (polls every
     `sector.poll_interval_s`), or cron once a minute with
     `--burst` (two fetches 30 s apart, which smooths a single
     dropped response):

     ```
     * * * * * cd /path/to/overhead && flock -n /tmp/overhead-poller.lock env PYTHONPATH=src python3 -m flights.poller --config config.yaml --burst >> data/poller.log 2>&1
     ```

   - Services and player: long-running processes under your
     platform's supervisor. Generic systemd sketches (adapt
     paths and the environment file; one unit per process):

     ```
     [Unit]
     Description=Overhead flights service
     After=network-online.target

     [Service]
     WorkingDirectory=/path/to/overhead
     EnvironmentFile=/path/to/overhead/overhead.env
     Environment=PYTHONPATH=src
     ExecStart=/usr/bin/python3 -m flights.server --config config.yaml
     Restart=on-failure

     [Install]
     WantedBy=multi-user.target
     ```

     The player unit is the same shape with
     `python3 -m display.player --config config.yaml` (no
     `--once`). The transit service likewise. Keep the secrets
     in the environment file, readable only by the service
     user, and out of git.

Output of this chapter: a running system, every surface fed,
and the exact commands and units recorded in the build log.

## 9. Running it

Goal: the human's system stays honest and boring for months.
What to watch, where it is recorded, and what to do when it
misbehaves.

Scheduling recap. The poller is the heartbeat (cron `--burst`
every minute, or `--loop`). The two MCP services and the
player are daemons. The geometry builder and the basemap
builder are run by hand, on change: geometry when the agency
changes shapes, basemaps when framing changes or the map
needs refreshing (monthly is plenty; OSM under a city changes
slowly, and the tile policy prefers few fetches).

Logs and audit logs. The services and player log to stderr,
which under systemd is the journal (`journalctl -u
overhead-flights` and friends) and under cron is wherever you
redirected. Each MCP service also writes an audit log in the
data dir (`flights-mcp-audit.jsonl`, `transit-mcp-audit.jsonl`):
one JSON line per tool call, with the tool, arguments, success,
and detail. When something looks wrong, the audit log answers
"who asked for what, and what did it return" without guessing.

When a feed is down. Read `data/state.json` first:
`feed_status` carries the provider, `ok`, the error text, and
`fetched_at`; `stale` is true when the last cycle failed. The
surfaces will already be showing FEED DOWN (that is the
contract working, not a second failure). Then check, in order:
the provider's status or your network, whether your cadence
has tripped a rate limit (slow down, never speed up), and for
airplanes.live, whether the key situation has changed again.
A down feed is an outage to wait out or a provider to switch
(the runner-up from ch. 2 is one config line), never a reason
to loosen the honesty rules.

Credit watching. OpenSky's remaining balance is persisted in
`data/credits.json` whenever a response carries the
`X-Rate-Limit-Remaining` header. Check it weekly at first. If
the balance trends toward `min_credits_reserve` before the day
resets, the usual causes are a cold callsign cache (transient,
first week), an unusually busy sky, or anonymous mode under a
busy approach path (the ch. 2 fix: register and authenticate).
Routes thinning out late in the day is the floor doing its
job; routes being wrong is never an acceptable fix.

Rate limits generally. The ADS-B throttle is one request per
second in code and the cadence is far below it. The transit
service is the only client of the agency feed and caches
departures for 15 s and vehicles for 5 s. If an agency
complains or throttles, the answer is a longer cache and a
slower poll, configured, not a second client sneaking around
the first.

Changing things later. Sector, alert rules, feeds, and the
surface set are all config-only edits. After editing: the
poller picks the config up on its next run (restart the loop
if you run `--loop`), the services and player need a restart,
and a framing change needs a basemap rebuild (`--force`).
Nothing about a new display requires new code: it requires a
new profile and the ch. 7 conversation.

## 10. Honesty rules

These rules bind the build, not just the prose. `docs/honesty.md`
is the full contract with the enforcing code named; this is the
list you are not allowed to break, including under pressure to
make a demo look good.

1. Never invent a position. Aircraft draw at a real fix or on
   the capped glide from it (dead reckoning along the fix's
   own heading and speed, at most `dead_reckon_max_age_s`).
   Train markers move only between two real fixes, along the
   track, never extrapolated, never schedule-derived. A fix
   older than `fix_freshness_s` is drawn stale, openly.
2. Never guess a route. Routes come from the gated chain in
   ch. 3 or they are unknown, and unknown renders as unknown.
   Tail numbers are never resolved. Airport names come from
   the table or the airport shows as a bare code.
3. Never invent a time. A departure with no scheduled and no
   predicted time does not appear. A scheduled-only time is
   marked "~" and styled as scheduled, never dressed as a live
   prediction.
4. Down is shown as down. A failed feed writes its failure
   into the state, and every surface renders FEED DOWN or a
   labelled waiting frame. Old data is never presented as
   live, and a failure-caused empty list is never drawn as an
   empty sky.
5. Estimates are labelled estimates. OpenSky per-airframe
   records are estimates, gated at 25 km before use and
   labelled wherever the services hand them out. Glided
   positions show their age by going hollow when stale. The
   context block's runway configuration is a wind heuristic
   and carries "derived": true; never present it as the
   tower's actual configuration.
6. Identity is fact or absent. An operator name comes from
   the human's curated file, the FAA registry, or the feed's
   own operator string; a role tag comes only from a curated
   pattern or the military hex block. Registry placeholder
   rows are not identities. Never import another user's tail
   list as verified fact.
6. Layers degrade to absent. Missing vessels, missing
   geometry, missing finals: the layer is not drawn. There is
   no placeholder data anywhere in this kit.
7. Alerts fire once per entry. Edge-triggered, silent while
   the aircraft stays. No alert streams.
8. Privacy is part of honesty. The config holds the human's
   location: `config.yaml` stays on their machine, out of git
   (the repo's `.gitignore` enforces this), and is never quoted
   into shared logs or issues beyond neighbourhood precision.
   Credentials exist only as environment variable names; the
   config loader refuses credential-shaped values, and so do
   you: if the human pastes a key into a chat or a file, move
   it to the environment and remove it from where it landed.

## 11. Acceptance checks

Run every check, in order, against the live system, and
report the results to the human with evidence (the build log
gets one line per check: what ran, what came back). A check
that fails is a build defect to fix, not a caveat to narrate.

1. Live sector check. Run the poller once, then read the
   sector (the `flights_sector` tool on the flights service,
   or `data/state.json` directly). Pick two or three aircraft
   from the result and find them, at the same moment, on a
   public tracker map (the ADS-B networks publish live maps).
   Callsigns must match, and positions must agree closely
   (within a kilometre or two, allowing for the tracker's own
   delay). An honestly empty sector at a quiet hour passes if
   the tracker agrees the sky is empty.
2. Feed-down drill. Break the feed deliberately: point
   `feeds.adsb.base_url` at an unreachable local address (for
   example `http://127.0.0.1:9`) in a scratch copy of the
   config, run the poller once against it, and confirm the
   state file reports `feed_status.ok` false with the error,
   then run the player once and confirm every map surface
   renders the FEED DOWN band. Restore the real config after.
   A system that has never been seen to fail honestly has not
   been tested.
3. Route spot-check. From the same state, take one resolved
   route and confirm the origin and destination against a
   public tracker's page for that flight. Then find one
   aircraft with a registration-style callsign (a tail number)
   and confirm it carries no route. Both halves matter: the
   chain must work, and it must refuse where refusal is due.
4. Both-surface render. Run the player with `--once` and
   verify every surface's frame exists and matches its
   profile's pixel size exactly:

   ```
   PYTHONPATH=src python3 -c "from PIL import Image; import sys; [print(p, Image.open(p).size) for p in sys.argv[1:]]" frames/*.png
   ```

   Compare each size against the profile. Then look at the
   frames side by side with the human (the ch. 7 check): each
   surface composed for its own glass, the same moment
   recognisable on all of them.
5. Transit check. Call `transit_board` on the transit service
   and compare the next departures for one stop against the
   agency's own app or site at the same moment. Scheduled-only
   rows must be the ones the agency also shows as scheduled,
   and must carry the "~" mark on the rendered board. If the
   rail map is in use, confirm one vehicle marker sits between
   two reported fixes (compare against the agency's live map)
   and not beyond the newest one.
6. Privacy scan. Run the publish scrub:

   ```
   scripts/privacy_scan.sh
   ```

   It must exit clean on the tree you built. This scan is what
   stands between a working local system and anything leaving
   the machine; never skip it before sharing files, logs, or a
   repo.
7. Config secret scan. Confirm the config carries no secrets:
   load it (the loader refuses credential-shaped values, so a
   successful load is evidence), and grep it for anything that
   looks like a key:

   ```
   grep -nE "(api[_-]?key|secret|token|password)\s*[:=]\s*[^ ]" config.yaml
   ```

   Every hit must be an `_env` field naming a variable, never
   a value. The values live in the environment and nowhere
   else.

When all seven pass, write the summary in the build log: the
sector, the feeds chosen, the surfaces built, the alert rules,
and the check results. That summary is the human's receipt for
the system, and the starting point for whoever maintains it
next, which may be you, in a later conversation, with no
memory of this one. Make it good.
