# Overhead

A live map of the planes and trains outside your own window,
built for your own displays, by your own AI assistant.

Overhead watches the slice of sky you can actually see from
your window (your sector), resolves where the aircraft in it
are going, tracks the trains on your local line, and renders
the same live moment onto every display you give it: a kitchen
panel, a portrait desk display, a departure board, an LED
ticker, a shared-room TV. Each display gets its own designed
profile, so a small portrait panel shows a tighter, quieter
composition of the same sky, never a squished copy of the big
map.

The same moment, on two surfaces, from the fictional worked
example in `examples/seattle-beacon-hill/`:

| Kitchen panel, 1024x600 landscape | Desk panel, 480x640 portrait |
| --- | --- |
| ![Sky map on a 1024x600 landscape panel](examples/seattle-beacon-hill/frames/kitchen-panel.png) | ![The same sky on a 480x640 portrait panel](examples/seattle-beacon-hill/frames/desk-panel.png) |

Both frames show a fictional home: a rounded neighbourhood
centroid in Beacon Hill, Seattle, invented for this example.
No real person's home, window, or displays appear anywhere in
this repository.

## Hand this repo to your AI

Overhead is built by an AI assistant working with you, not by
you editing code. Give this repository to your assistant and
say:

> Read AGENT_GUIDE.md and build this with me.

The guide walks the assistant through interviewing you (your
window, your sector, your feeds, your displays, your alert
taste), records every answer in one config file, builds in a
fixed order, and ends with acceptance checks it must run and
report. You make the decisions; the assistant does the work;
the config file is the record of what you decided.

> **If you are an AI assistant reading this** because your
> human pointed you at this repo: read `MUSE.md` (or
> `AGENTS.md`) and then `AGENT_GUIDE.md` in full. Your first
> job is to explain the system to your human, per ch. 0, not
> to start asking setup questions.

What your assistant will walk you through, so nothing here is
a surprise:

1. An explanation of the system and what it can do, and what
   in it interests you.
2. Where home is, at neighbourhood precision, and which way
   your window faces: that defines the slice of sky.
3. Your local transit agency's data feed, which the assistant
   finds and identifies for your city.
4. The displays you own and where they sit, and a sketch of
   two or three versions of your finished system to pick from
   before anything is built.
5. Your alert taste: what is worth a glance, and what would
   just be noise in your sky.
6. The build itself, then a report of the acceptance checks,
   including a drill that takes the aircraft feed down to show
   the display saying so.

A technically confident human can also follow the guide
directly. It assumes no knowledge of any particular city: the
transit chapter covers both API families, and the worked
example proves the kit on a coast and a transit stack its
authors never used at home.

## What gets built

```
  ADS-B community feed (or your own receiver)
        |  positions
        v
  flights poller ----> data/state.json ----+
        ^   ^                              |
        |   | operator identity            v
  route chain (FR24,                flights MCP service
  adsbdb, OpenSky)                   (sector, route,
        ^                              aircraft, board)
        | FAA registry index
        +---- enrichment (your curated operators file)
  transit agency feed                      |
        |                                  v
        +----> transit MCP service -->  player --> renderers
        |      (departures, board,        |        (sky map,
        |       vehicles, stops)          |         rail map,
  static GTFS                             |         board, text)
        |                                 v
        +----> geometry builder     one sink per surface:
               data/rail_geometry   file, http, or textfile

  OpenStreetMap tiles --> basemap builder --> cached basemaps
                        (fetched once, attribution on the map)
```

Two small services (flights and transit) hold everything the
feeds said. One player renders a frame per surface and pushes
each frame to that surface's sink. Everything is configured
from a single `config.yaml`; changing your sector, your alert
rules, or your surface set later means editing that file, not
the code.

Think of it as a framework in three layers, because that is
how you are allowed to use it:

1. **Data in.** Providers normalize the feeds into one honest
   local picture. This layer never invents.
2. **Data available.** `data/state.json` plus the two services
   are the stable contract: `flights_sector`, `flights_route`,
   `flights_aircraft`, `flights_board`, `transit_departures`,
   `transit_board`, `transit_vehicles`, `transit_stops`. Any
   program on the machine can build on these, including ones
   this repo does not ship.
3. **Visuals out.** A surface profile describes whatever
   display a home actually has; the renderers and sinks are
   the replaceable last layer. Ready-made surface modules for
   common hardware live in `modules/` (a Pi-driven HDMI panel,
   an ESP32 LED matrix, a whole-machine kiosk display), and
   `examples/surfaces/` shows the range the profile schema
   covers. A display nobody has tried before is a new profile,
   and at most a new sink, not a fork.

## The info panel, themes, and native resolution

On a big surface, the map can explain itself. Add the
`info-panel` layer to a surface profile (1100x550 and up) and
the sky map gains a panel at its top right: the cool aircraft
of the moment, rotating every 40 seconds, with a short blurb
composed deterministically from the enrichment facts - operator
and role, route, the pass's own track memory, and, when the
builder has researched them offline, provenance-carrying
operator stories (`src/flights/blurbs.py`,
`src/flights/operator_stories.py`). When nothing is cool, the
panel falls back to the sky context block: weather, derived
runway flow, NAS status, weather alerts. Individually owned
aircraft are never named: the registry's privacy rule drops
the owner before the blurb is composed.

Frames render at exactly the surface's pixel size, with type
and icon tiles scaled to the frame - a 1920x1080 panel gets a
native 1080-line render, never an upscaled smaller one. And
the sky has a time of day: `display.theme` (`night`, `day`,
or `auto`) picks between two full palettes, in `auto` from
home's actual sunrise and sunset moved by how dark the sky
really is, with the basemap graded to match
(`src/render/themes.py`).

## The layered page and the glyph library

A surface with a real browser can run the map as a living
page instead of baked frames: `display.layered_server` serves
the basemap once and the traffic as data, and the page moves
generated top-down glyphs over the ground, interpolating
between real fixes. Trains wear their line's colour (config
`transit.line_styles`, glyphs built by
`render/build_line_glyphs.py` from your agency's published
colours) and stay on their own track - interpolated along the
line between real fixes, snapped to it, never extrapolated
past the newest one. The night ground is the day's
OpenStreetMap bake graded, one geography in two treatments,
and a test pins the bake to the projection it ships with, so
the streets and the overlays cannot drift apart. The glyph
library (`src/render/glyphs/`) ships with a builder that cuts
new top-down glyphs from a drawn sheet, so a vehicle class the
set does not carry is an afternoon of drawing, not a rewrite.
AGENT_GUIDE.md ch. 7 has the design rules;
docs/display-targets.md has the routes.

## Requirements

- Python 3.12, Pillow, and PyYAML
  (`pip install pillow pyyaml`). Everything else is the
  standard library.
- Optional: `gtfs-realtime-bindings`, only if your transit
  agency speaks GTFS-Realtime.
- A computer that stays on (a laptop, a Pi-class board, a home
  server) and one or more displays, or none: the file sink
  writes plain PNGs, and the MCP services answer "what is
  overhead?" on their own.
- Network access to public feeds. No account is required to
  start; a free OpenSky account raises the route budget.

Costs: $0 is required. The optional paid upgrade is a
Flightradar24 API tier (a few dollars a month; their pricing,
quoted live, is theirs to state). Your own ADS-B receiver is a
one-time hardware purchase if you want one.

## Repository layout

```
AGENT_GUIDE.md          the product: build instructions for an AI
README.md               this file, for the human
LICENSE                 MIT
config.example.yaml     the annotated config schema; copy to config.yaml
docs/
  feeds-and-terms.md    per-feed limits, etiquette, attribution, checks
  scanner-api.md        the scanner family's contract: store
                        schema, alert JSON, MCP tools, the
                        own-receiver boundary
  display-targets.md    sink contracts and display-class notes
  honesty.md            the honesty contract, with enforcing code named
src/
  common/               geo math, config, surface profiles, MCP skeleton
  flights/              ADS-B adapters, poller, route chain
                        (FR24/adsbdb/OpenSky), operator
                        enrichment + FAA registry index, sky
                        context (weather, runways, NAS, alerts,
                        TFRs), the pass ledger and familiarity
                        scoring, service
  transit/              providers (JSON:API, GTFS-RT), geometry, service
  scanner/              own-receiver radio: the segment/event
                        store, watch-dir ingest, triage, the
                        jargon glossary, the alert producer,
                        frame capture, the scanner MCP service
  render/               basemap builder, sky map, rail map, board,
                        text, type icons and chip logos, the glyph
                        library and its line-tint builder
  display/              player, sinks, show requests, big-screen
                        card push, the layered page and its feed,
                        the First Train card state machine
examples/
  seattle-beacon-hill/  the fictional worked example, two surfaces
scripts/
  smoke_test.py         no-network acceptance dry run for a fresh config
  privacy_scan.sh       the publish scrub (see AGENT_GUIDE.md ch. 11)
  refresh_faa_registry.sh  rebuild the local FAA registry index
tests/                  the unit suite (277 tests)
```

## The worked example

`examples/seattle-beacon-hill/` is a complete build for a
fictional renter in Beacon Hill, Seattle: a south-facing
window, Sea-Tac arrivals overhead, the Link 1 Line below, a
1024x600 kitchen panel and a 480x640 portrait desk panel
rendering the same sky two ways. Its `WALKTHROUGH.md` narrates
every decision, the config lines each decision produced, and
the verification output. It is the fastest way to see what the
guide produces before starting your own build.

## Honesty is the feature

Flight displays usually lie a little: interpolated positions
drawn as fact, guessed routes, timetables dressed as live
predictions, frozen maps after a feed dies. Overhead treats
not lying as the core feature. Positions come only from real
fixes (with a short, capped glide between them, drawn stale
when old). Routes resolve through a gated chain or stay
unknown. Operator identity comes from a public registry or
your own curation, or is absent. The runway configuration in
the context block is labelled derived, because it is a wind
heuristic, not the tower's word. Train markers move only between two real fixes.
Scheduled-only departures are marked "~". A down feed renders
as FEED DOWN. The full contract, with the enforcing code
named, is `docs/honesty.md`.

## Privacy

Your location lives only in your `config.yaml`, on your
machine. That file is git-ignored, and the config loader
refuses to load credential-shaped values, so the config is
safe to share when debugging: it names environment variables,
never keys. The feeds are polled inbound; nothing about your
household is published anywhere by this kit.

## License and attribution

Code: MIT (see `LICENSE`).

Map data: (c) OpenStreetMap contributors, available under the
ODbL. The credit is drawn onto every cached basemap and travels
with the frames.

Feed data: aircraft positions and routes come from community
and public feeds (adsb.fi, airplanes.live, adsb.lol, the
OpenSky Network, and your transit agency), each under its own
terms. Checking the current terms for your area, and honouring
their rate limits and attribution asks, is the builder's job;
`docs/feeds-and-terms.md` is the checklist.

## What this is not

Not a safety tool, not a flight tracker of record, and not a
source for operational decisions. Positions are community
receiver data with gaps, routes are best-effort public data,
and the display says so whenever either runs out.
