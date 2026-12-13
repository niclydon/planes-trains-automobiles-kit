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
  therefore provides no routes at all; routes stay unknown
  until a free account's OAuth2 client credentials are
  configured. An authenticated account also raises the daily
  budget.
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

## Flightradar24 (optional, not wired by default)

- What it would provide: route cross-checks and richer
  enrichment than OpenSky alone, on a paid tier with your own
  API token (`feeds.fr24.token_env` names the environment
  variable).
- Status in this kit: the config reserves the settings and
  nothing more. No FR24 client ships in this version, so
  enabling `feeds.fr24.enabled` changes nothing until a builder
  wires a client in. The guide presents FR24 as an optional
  upgrade, never a requirement, and the fictional worked example
  deliberately runs without it.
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
