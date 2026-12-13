# Feeds and terms

Overhead invents no data. Every dot on the map comes from a public
feed, and every feed has terms, limits, and an attribution debt.
This file is the per-feed record: what each feed provides, the
etiquette the code implements, and what to check in the feed's
current terms before relying on it.

Feed terms and endpoints move. Treat every line below as a claim
to verify live at build time, not as a permanent fact. When you
build an Overhead system, date the checks you actually ran by
filling in the "Last checked" line under each feed. An undated
line means nobody has checked yet.

## adsb.fi (default ADS-B positions)

- What it provides: live aircraft positions from a community
  receiver network, in the readsb JSON shape. Endpoint used:
  `GET {base}/api/0/lat/{lat}/lon/{lon}/dist/{nm}`.
- Key: none for the open data endpoint as configured.
- Etiquette as implemented: the terms ask for at most one request
  per second. `src/flights/adsb.py` enforces a module-level
  throttle of one request per second across all callers in the
  process, and the default poll cadence (one fetch per 30 s, or
  two fetches 30 s apart per minute under cron) is far below it.
  Do not raise the poll rate to look "more live"; the map's dead
  reckoning exists precisely so a polite cadence still looks
  smooth.
- Check before relying on it: the current terms of use for the
  open data API, whether personal display use is in scope for
  your area, and any attribution wording the terms ask for.
- Last checked: ____-__-__ by ________ (fill in at build time)

## airplanes.live (alternative ADS-B positions, key-required)

- What it provides: the same readsb-shaped position data from a
  separate community network. Endpoint used:
  `GET {base}/v2/point/{lat}/{lon}/{nm}`.
- Key: REQUIRED. Verified live in December 2026: the point API
  answers HTTP 403 "Missing or invalid API key" when no key is
  supplied. The kit's adapter currently sends no key (the config
  has no key field for this provider), so as shipped this
  provider returns 403 and the poller reports the feed as down.
  Do not select it until key support has been wired into
  `src/flights/adsb.py`; use adsb.fi, adsb.lol, or a local
  receiver instead.
- Etiquette as implemented: same one-request-per-second throttle
  in `src/flights/adsb.py`; it is shared by all three community
  providers, so switching providers does not reset your manners.
- Check before relying on it: how to obtain a key and its cost,
  current terms, rate guidance, and coverage for your location
  (compare a live query against the other providers; community
  coverage varies street by street).
- Last checked: 2026-12-13 by the kit authors (key requirement);
  the rest is for the builder to fill in: ____-__-__ by ________

## adsb.lol (alternative ADS-B positions)

- What it provides: the same readsb-shaped position data, another
  independent community network. Endpoint used:
  `GET {base}/v2/lat/{lat}/lon/{lon}/dist/{nm}`.
- Key: none as configured.
- Etiquette as implemented: same shared throttle, same cadence.
- Check before relying on it: current terms and your local
  coverage, as above.
- Last checked: ____-__-__ by ________ (fill in at build time)

## A local receiver (readsb / dump1090)

- What it provides: positions from your own antenna and SDR,
  served as the same readsb JSON the community feeds use. Set
  `feeds.adsb.provider: local` and point `base_url` at your
  receiver's JSON (for example a tar1090 `aircraft.json`).
- Key: none; it is your hardware.
- Etiquette as implemented: the throttle still applies, which is
  harmless on a LAN. The real benefits are reliability (no
  third-party uptime), privacy (nobody else sees your queries),
  and coverage of exactly the sky your antenna sees.
- Check before relying on it: your receiver's own placement and
  range. A local receiver that cannot see the sector is worse
  than a community feed that can; the acceptance checks in
  AGENT_GUIDE.md ch. 11 will show you which you have.
- Last checked: ____-__-__ by ________ (fill in at build time)

## OpenSky Network (routes, not positions)

- What it provides: route resolution. The
  credit-costing `GET /api/flights/aircraft?icao24=` endpoint
  reports a recent flight for one airframe, including estimated
  airports, which Overhead accepts only through the 25 km gate
  described in AGENT_GUIDE.md ch. 3. The formerly free
  `GET /api/routes?callsign=` endpoint has been REMOVED by
  OpenSky (answers 404; verified 2026-12-13). The resolver
  still probes it once per process and latches it off.
- Key: flight history is authenticated-only (anonymous
  requests get 403; verified 2026-12-13). Anonymous mode
  therefore provides no routes from OpenSky itself; in the
  chain (guide ch. 3) adsbdb still answers for free, and FR24
  answers when enabled. An authenticated account also raises
  the daily budget.
- Budgets: anonymous use is about 400 credits per day (usable
  for the state-vector endpoints, not for flight history);
  authenticated use is about 4,000 credits per day. Overhead
  protects the budget three ways: a 7-day callsign cache, a
  45-minute per-airframe cache, and a reserve floor
  (`feeds.opensky.min_credits_reserve`, default 40) below which
  the credit-costing step stops running. The remaining balance
  is read from the `X-Rate-Limit-Remaining` response header and
  persisted in `data/credits.json`.
- Credentials: the client id and secret live only in the
  environment variables named by `feeds.opensky.client_id_env`
  and `client_secret_env`. They are never written into config.
- Check before relying on it: the current credit costs per
  endpoint and per-day budgets (they have changed before), the
  attribution OpenSky asks for (cite the OpenSky Network when
  you show route data publicly), and the terms for display use.
- Last checked: ____-__-__ by ________ (fill in at build time)

## adsbdb (routes: the schedule database)

- What it provides: a callsign -> flightroute mapping from a
  free community database: which airports a flight number
  serves. Endpoint used: `GET https://api.adsbdb.com/v0/callsign/{callsign}`.
- Key: none.
- Etiquette as implemented: only airline-shaped callsigns are
  asked (an ICAO designator plus digits); anything else is a
  local miss, never a request. Answers are cached by the route
  chain for 7 days (`data/route_cache.json`), so a scheduled
  flight number costs at most one request a week.
- The honest limit: it is a schedule table. For a flight
  number serving several legs it can name a different leg than
  the one overhead, which is why the chain asks FR24's live
  observation first (guide ch. 3).
- Check before relying on it: the project's current terms and
  any rate guidance on adsbdb.com.
- Last checked: ____-__-__ by ________ (fill in at build time)

## Flightradar24 (routes: live positions, optional paid tier)

- What it provides: live flight positions with origin and
  destination airports, for every aircraft in a bounding box.
  Endpoint used: `GET https://fr24api.flightradar24.com/api/live/flight-positions/full?bounds=...`.
- Status in this kit: the client ships (`src/flights/fr24.py`)
  and is the route chain's first network source when
  `feeds.fr24.enabled` is true. The fictional worked example
  deliberately runs without it.
- Two endpoint facts, verified live in December 2026: the API
  base is `/api`, NOT `/api/v1`; and the FR24 edge rejects
  non-browser user agents with a fake maintenance page
  (HTTP 403), so the client sends a browser User-Agent. A
  maintenance page in response to a hand-rolled call is this,
  not an outage.
- Key: your own, from a paid FR24 API tier. It lives only in
  the environment variable named by `feeds.fr24.token_env` and
  is sent as an Authorization bearer header.
- Etiquette as implemented: one sector call serves the whole
  sky and is cached to a file for four minutes
  (`data/fr24_sector.json`); matching is by Mode S hex only,
  because FR24's per-flight lookups take commercial flight
  numbers, not the ATC callsigns ADS-B carries.
- Check before relying on it: current pricing and tier limits,
  quoted live by FR24, and whether the tier's terms allow a
  home display.
- Last checked: ____-__-__ by ________ (fill in at build time)

## AIS (optional vessel layer, not wired by default)

- What it would provide: ship positions for homes near a
  harbour, drawn on the sky map's `vessels` layer.
- Status in this kit: the config reserves `feeds.ais` (an
  `enabled` flag and an optional bounding box, derived from the
  frame when null), and the sky renderer draws vessels whenever
  the state file carries them. No AIS client ships in this
  version; a builder near water wires their chosen AIS source
  into the poller and the layer lights up. Nothing about vessels
  is ever fabricated in the meantime: no state, no ships.
- Check before relying on it: the AIS source's terms, key
  requirements, and coverage for your harbour.
- Last checked: ____-__-__ by ________ (fill in at build time)

## The context sources (weather, runways, delays, alerts)

Four free, keyless sources feed the context block
(`src/flights/context.py`; guide ch. 5). Each is fetched at
most once per five minutes and cached as its raw payload; a
failed refresh serves the last good cache marked stale.

- FAA aircraft registry (operator identity): the releasable
  aircraft database from registry.faa.gov, downloaded by
  `scripts/refresh_faa_registry.sh` and indexed locally by
  `src/flights/build_faa_index.py`. One etiquette note that
  cost real debugging time: the registry's CDN rejects the
  default curl user agent, so the script presents a browser
  UA, and it validates the zip before trusting it. The
  registry is a bulk download, not an API; there is nothing to
  rate-limit, and a weekly refresh is plenty.
- aviationweather.gov (METAR/TAF for the home airport):
  `GET /api/data/metar` and `/api/data/taf` under
  `https://aviationweather.gov/api/data`, documented at
  aviationweather.gov/data/api. US government weather data,
  public domain.
- FAA NAS status (delay programs):
  `https://nasstatus.faa.gov/api/airport-status-information`,
  the AIRPORT_STATUS_INFORMATION XML behind fly.faa.gov's NAS
  status pages. (The legacy xmlAirportStatus.jsp now redirects
  there.) Absence of your airport in every list is the feed's
  own statement that no program is in effect, and the block
  reports exactly that.
- National Weather Service alerts (US):
  `GET https://api.weather.gov/alerts/active?point={lat},{lon}`.
  The API asks for a descriptive User-Agent; the client sends
  one. No key.
- Last checked: ____-__-__ by ________ (fill in at build time)

## OpenStreetMap (the basemap under everything)

- What it provides: the map tiles the renderers draw on. Tiles
  are fetched once at build time by `src/render/basemap.py`,
  stitched, rescaled to each surface's exact effective zoom, and
  cached. Frames then render offline; the map is not re-fetched
  per frame.
- Attribution owed: map data is (c) OpenStreetMap contributors,
  available under the ODbL. The credit is drawn onto the cached
  basemap image itself, so it travels with the map wherever a
  frame is shown. Do not strip it.
- Etiquette as implemented: the OSM tile usage policy asks bulk
  and repeated downloading to stay modest. Building a basemap
  fetches the tiles covering one frame per surface, once, and
  caches them; rebuilding happens when framing changes or the
  map needs refreshing, not on a timer. Use a descriptive
  User-Agent (the builder does) and never point a per-frame
  renderer at the tile servers.
- Check before relying on it: the current tile usage policy,
  especially if you plan many surfaces or very large frames.
- Last checked: ____-__-__ by ________ (fill in at build time)

## Your transit agency (departures, vehicles, shapes)

- What it provides: everything on the rail side. Depending on
  the agency, that is a JSON:API-style predictions API (the
  `jsonapi` provider, modelled on the MBTA v3 dialect) or
  GTFS-Realtime TripUpdates and VehiclePositions plus a static
  GTFS bundle (the `gtfsrt` provider).
- Key: many agencies are keyless at low request rates. When a
  key exists, it lives only in the environment variable named by
  `transit.api_key_env` and is sent in the header named by
  `transit.api_key_header`.
- Etiquette as implemented: the transit MCP service is the only
  piece that talks to the agency feed, so rate limits are spent
  in exactly one place. Departures are cached 15 s and vehicle
  fixes 5 s inside the service; the geometry builder fetches
  shapes once and caches them in `data/rail_geometry.json`.
- Check before relying on it: the agency's developer terms,
  rate limits, whether a key is required, and the attribution
  the agency asks for. Also check feed coverage honestly: a
  TripUpdates feed that only publishes deviations produces a
  thin board, and the correct response is a fuller feed, never
  invented rows.
- Last checked: ____-__-__ by ________ (fill in at build time)
