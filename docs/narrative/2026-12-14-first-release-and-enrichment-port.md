# First release and the enrichment port

A working private system that drew the planes and trains
outside one window onto that home's own displays had been
running and improving for months, which meant every design
answer in it was entangled with one person's address, feeds,
credentials, and hardware, so the decision was to rebuild it
as a public kit: the same system, generalized until a stranger
could hand it to their own AI assistant and get a version for
their window, their transit agency, and their displays.

## The privacy constraint came first

Everything else in this repository is downstream of one rule:
nothing about the reference home ships. No coordinates beyond
a fictional example, no callsign history, no feed credentials,
no network addresses, no screenshots of the real displays.
The enforcement is mechanical, not editorial:
`scripts/privacy_scan.sh` greps the tree for coordinate
shapes, private network ranges, credential-shaped strings,
and the reference deployment's service ports, and it runs
before every publish. The worked example is a fictional home
(Elena, Beacon Hill, Seattle: a rounded neighbourhood
centroid, labelled fictional in every file that mentions her)
chosen on a coast and a transit stack the reference system
never used, precisely so the example proves the kit rather
than transcribing the original.

Rejected alternatives: publishing the reference code with the
secrets scrubbed (the structure itself leaked the home: sector
geometry, curated operator lists, surface inventory), and a
docs-only release (a description of a system is not a system;
the kit's premise is that an AI assistant builds from working
code plus a guide).

## First release, 2026-12-13 (commit 0c597d5)

The kit's shape, in three layers:

1. **Data in.** A flights poller normalizes community ADS-B
   feeds (adsb.fi, adsb.lol, airplanes.live, or a local
   readsb) into one state file; a transit layer speaks both
   transit API families (MBTA-style JSON:API and GTFS-Realtime
   with static GTFS) behind one provider interface.
2. **Data available.** The state file plus two small local
   MCP services (flights on 8077, transit on 8078) answer
   sector, route, aircraft, departures, board, vehicles, and
   stops queries. These are the stable contract.
3. **Visuals out.** A surface profile describes any display
   (size, orientation, colour capability, role, viewing
   distance, density, alert mode); renderers compose per
   surface; a player pushes frames or text lines through
   file, HTTP, and textfile sinks.

Decisions worth recording:

- **One fictional worked example, fully run.** The Seattle
  example was executed end to end against live feeds during
  the build (Sound Transit GTFS static, OneBusAway GTFS-RT
  with the public demo key, adsb.lol for positions), and its
  frames in the repo are that run's real output. The dry run
  found real bugs the tests had missed: a readsb dialect that
  puts aircraft under the key `ac`, a rail basemap inheriting
  the sky frame's scale, and a player seam that unwrapped the
  wrong board key.
- **OpenSky's route API is gone.** `/api/routes` answers 404
  and `/api/flights/aircraft` is authenticated-only (both
  verified live 2026-12-13). The resolver latches both facts
  per process, treats anonymous mode as positions-only, and
  guards the credit-costing step with a reserve floor.
- **Carrier logos were cut from v1.** Redistribution terms
  for airline marks are not the kit's to grant. The renderer
  keeps a user-supplied logo slot; agency roundels are
  user-supplied for the same reason.
- **Honesty is a feature with a chapter.** The guide's ch. 10
  and `docs/honesty.md` bind every other chapter: no invented
  positions (dead reckoning only along a real fix's own
  heading and speed, capped), no guessed routes, a down feed
  drawn as down.

The release tree was 62 files, 88 unit tests, and a smoke
test that builds basemaps, polls, serves, and renders offline
fixtures.

## Documentation as the product surface (50f83dd)

The kit's user is an AI assistant as much as a person, so the
second commit built the on-ramps for one: `MUSE.md` and
`AGENTS.md` at the root (the files assistants auto-load in a
fresh repo) directing the assistant to the guide, and a
rewritten guide ch. 0 that orders the work as *explain first,
then interview, then sketch the person's version, then build*.
The explanation script covers what the system is, what it
shows, alerts, the per-surface design philosophy, the honesty
contract, and what it costs to run (free community feeds, a
free OpenSky account for routes, nothing leaving the user's
machine). The README gained a note addressed to the assistant
itself and a six-step preview of the walkthrough for the
human.

## Framework framing, surface examples, modules (53145e2)

The third commit named the three-layer shape a framework in
the README and guide, and added `examples/surfaces/`: three
surface profiles spanning the range the schema covers, in one
working config whose single player run produces all three: a
7-inch 1024x600 HDMI panel as the main map, a Pi Zero class
board driving a 3.5-inch portrait display with its own
framing and reduced density, and a 24x32 LED matrix receiving
text lines (with a dot-matrix preview rendered from the actual
lines file in the same 3x5 font the firmware uses).

It also opened `modules/`, the library of receiver-side code
for hardware classes: `pi-viewer` (the HTTP display contract
implemented for any Pi-class board and panel) and
`esp32-led-matrix` (MicroPython firmware paging and scrolling
the text lines, with the panel driver isolated in one function
because wiring is the part no kit can know). The module index
defines what a module is and lists the 15-inch panel module as
planned, to land when its reference build exists. Modules are
how the library grows: a new display class is a profile, at
most a module, never a fork.

## The enrichment port, 2026-12-13 to 14 (9b8542e..d7cdae1)

The reference system had grown an enrichment layer after the
kit's first release, and the standing rule for this project is
that estate-proven features are ported to the public kit,
generalized and privacy-scanned, in that order. The port
landed as five commits:

- **Type icons** (9b8542e): a shipped silhouette set (eleven
  categories, from airliner-widebody to heli-heavy) mapped
  from ICAO type designators, drawn in the chip's icon slot
  when no carrier logo is present. Unlisted designators fall
  back by class; the fallback is a drawing choice only.
- **The route chain** (1bc2aba): FR24 (a real client now, the
  human's own paid token as an environment variable), then
  adsbdb, then credit-guarded OpenSky, in a dedicated routes
  module. adsbdb is a schedule table, and the port keeps the
  lesson the reference system learned from it: a multi-leg
  callsign can return a leg the aircraft is not flying, so
  adsbdb routes are stamped with their source everywhere they
  are stored or shown. Verified live during the port: of six
  aircraft in the example sector, adsbdb resolved five,
  including one schedule leg that did not match the aircraft's
  actual position, which is the documented failure mode.
- **Enrichment and context** (d06df64): operator identity
  (curated operators file, then hex-block labels, then a
  registry index built from the FAA's public releasable
  database, then the feed's owner string; placeholder registry
  rows display nothing; roles are never guessed), the chip's
  second line as a fallback chain (route, else operator and
  role, else ROUTE UNKNOWN), and the context block: METAR
  weather, a runway-in-use derivation from the METAR wind
  labelled DERIVED, FAA NAS status, and NWS alerts, all cached
  and failing independently of the aircraft state.
- **Big-screen cards** (53fb0e1): a card push for shared
  big displays against a documented card contract, the
  reference system's shared-room surface generalized: option,
  render, and proof cards with expiries, designed for a screen
  other people can see.
- **Docs and config** (d7cdae1): guide, example configs, and
  terms documentation for all of it.

The port was built in the open by two efforts in parallel and
reconciled to the program lane's version before publishing;
the tree carries one implementation of each feature, not two.
Final state: 104 files, 154 tests passing, privacy scan clean,
and the Seattle example re-run live against the ported code
(context line reading the real KSEA METAR and its derived
runways on the kitchen frame).

## What is deliberately not here

The reference system's data (its sector, its curated local
operators, its feed credentials, its display inventory beyond
the generic classes in `examples/surfaces/`), any bundled
airline or agency marks, and any client for a paid feed beyond
the FR24 wiring the config documents. AIS vessels remain an
optional layer with no bundled client. The kit's boundary is
the framework: data in, data available, visuals out, and a
guide that walks the next home through making it theirs.

See `CHANGES.md` for the chronological diff summary.

> Executed by Nova (Muse, Meta), from the build and port
> records of 2026-12-13 and 2026-12-14.
