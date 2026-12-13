# Worked example: Beacon Hill, Seattle (fictional)

Elena is fictional. She rents a south-facing flat in Beacon
Hill, Seattle, under the Sea-Tac arrival path, two minutes from
Beacon Hill station on the Link 1 Line. Her home coordinates in
`config.yaml` (47.579, -122.311) are a rounded neighbourhood
centroid with no street address; they land within a few hundred
metres of the station, which is the level of precision a
display like this needs and the most that should ever be in a
shareable file.

This walkthrough records a real dry run of the kit against live
feeds on 2026-12-13, using exactly the `config.yaml` in this
directory. The aircraft, trains, and times below were live at
that moment; yours will differ, and that is the point.

## The decisions, as the guide walks them

- **Sector (guide ch. 1).** The window faces south. Bearings
  130 to 250 degrees cover the view from southeast to west
  southwest; 25 km reaches past Sea-Tac; 8,000 ft keeps the
  display to traffic that is visibly arriving or departing
  rather than high overflights.
- **Feeds (ch. 2).** ADS-B from a community aggregator (see
  "what the dry run found" below for why this config names
  adsb.lol). OpenSky anonymous to start.
- **Transit (ch. 4).** Sound Transit publishes a static GTFS
  bundle; OneBusAway Puget Sound serves the GTFS-Realtime
  feeds. The 1 Line's feed id is `100479`; its rider-facing
  name, "1 Line", comes from the static bundle and is what the
  board shows. Beacon Hill's platforms are stop `99240`
  (northbound, toward Lynnwood) and `99121` (southbound,
  toward Federal Way). Corridor stations SODO, Beacon Hill,
  and Mount Baker anchor the geometry: the corridor rule kept
  3 track polylines (3,519 points) and dropped the rest of the
  route's shape variants.
- **Alerts (ch. 6).** Widebody, helicopters, and below
  2,500 ft. The within-2-km rule is deliberately off: the flat
  is not that close to the flight path, and the low-altitude
  rule already catches the arrivals she cares about. The dry
  run shows the known tradeoff of the below-ft rule near an
  airport: it fires often (3 of 6 aircraft in the sector in
  the render run). Elena keeps it because a low arrival is
  exactly what she glances at the panel for; the guide names
  the cost so the choice is informed.
- **Surfaces (ch. 7).** Two profiles, one data layer. The
  kitchen panel (1024x600 landscape, full density, alerts as a
  map band) hangs across the room; the desk panel (480x640
  portrait, designed portrait rather than rotated, reduced
  density with at most 5 labels, alerts as a full card) sits
  at arm's length. Same sky, two designs.

## What the dry run found (all live, 2026-12-13)

- **ADS-B provider reality.** adsb.fi answered HTTP 400 from
  the build network; airplanes.live now requires an API key
  (HTTP 403 without one, and this version of the kit has no
  key support for it); adsb.lol answered normally, so this
  config uses it. The run also caught a real bug: readsb-style
  feeds put the aircraft list under the JSON key `ac`, not
  `aircraft`; the adapter now accepts both. Pick your provider
  by what answers from your own network, and expect this
  landscape to keep moving.
- **Routes are authenticated-only now.** OpenSky has removed
  its free `/api/routes` endpoint (404) and flight history
  answers 403 to anonymous requests. Running anonymous, as
  this example does, every route stays unknown: the chips show
  callsign, type, altitude, and distance, and the alert card
  prints "route unknown" rather than inventing one. A free
  OpenSky account (config `feeds.opensky.mode: authenticated`,
  credentials in environment variables) is what turns routes
  on; the resolver's caches and 25 km estimate gate then apply
  as guide ch. 3 describes.
- **The sky at render time.** 6 aircraft in sector, 3 alerts
  (all "below 2500 ft"), including a JAL 787-9 at 2,000 ft,
  3.0 km out. The two sky frames below are the same moment on
  both surfaces.
- **The trains at render time.** 18 vehicles live on the
  1 Line; the board showed northbound departures at 1, 10, 22,
  and 33 minutes and southbound at due, 7, 18, and 31. Vehicle
  markers carry their headsigns (Lynnwood City Center /
  Federal Way Downtown), interpolated along the track between
  real GPS fixes.
- **The feed-down drill (acceptance check, ch. 11).** A copy
  of this config was pointed at a dead local feed. The poller
  wrote state with the feed marked down, and the kitchen frame
  shows the basemap with a red FEED DOWN band naming the
  provider and the error, and no aircraft. A down feed looks
  down; it never looks like an empty sky.

## Frames

- `frames/kitchen-panel.png` - the sky, kitchen panel
- `frames/desk-panel.png` - the same moment, desk panel
- `frames/rail-panel.png` - the 1 Line, kitchen panel
- `frames/board.png` - Beacon Hill departures (rendered at
  kitchen size to show the board layout)
- `frames/alert-card.png` - the desk panel's alert card for
  the first alert of the render run
- `frames/feed-down.png` - the feed-down drill

## Running it yourself

From the repo root, with this directory's config:

```sh
pip install pyyaml pillow gtfs-realtime-bindings
PYTHONPATH=src python3 -m flights.poller --config examples/seattle-beacon-hill/config.yaml --once
PYTHONPATH=src python3 -m transit.geometry --config examples/seattle-beacon-hill/config.yaml
PYTHONPATH=src python3 -m render.basemap --config examples/seattle-beacon-hill/config.yaml --kind both
PYTHONPATH=src python3 -m transit.server --config examples/seattle-beacon-hill/config.yaml &
PYTHONPATH=src python3 -m flights.server --config examples/seattle-beacon-hill/config.yaml &
PYTHONPATH=src python3 -m display.player --config examples/seattle-beacon-hill/config.yaml --once
```

The OneBusAway URLs in the config carry OneBusAway's public
demo key (`key=TEST`), published for trials like this one.
Request a free personal key from OneBusAway before running
this for real; rate limits on the demo key are not yours to
spend.
