# Surface examples: one framework, four points in its range

First, what this kit actually is, because these examples only
make sense in that light: **a framework, in three layers.**

1. **Data in.** Providers pull aircraft positions from
   community ADS-B feeds (or a local receiver), routes from
   OpenSky, and transit departures and vehicle positions from
   the local agency, and normalize all of it into one honest
   local picture. Nothing is invented at this layer, ever.
2. **Data available.** That picture is published two ways: a
   state file (`data/state.json`) and two small local services
   (the flights and transit MCP servers) that answer questions
   like "what is in my sector", "where is that aircraft going",
   and "next departures from my stops". Anything on the
   machine can consume them; they are the stable contract.
3. **Visuals out.** A surface profile describes any target a
   person happens to own (its real size, orientation, colour
   capability, role, and how far away it is viewed from), and
   the renderers and player turn the data into frames or text
   lines composed for exactly that target, delivered through
   file, HTTP, or text sinks. A surface nobody has seen before
   is a new profile, and if needed a new sink, not a fork.

Nobody knows in advance what display a given home will use,
and the framework does not care. The four profiles in this
directory are not recommendations; they are four points
spanning the range the profile schema covers, from a full
colour map down to a field of single-colour dots that cannot
draw a map at all. They are defined in a full working
`config.yaml` (same fictional Beacon Hill home as
`examples/seattle-beacon-hill/`, so the frames here and there
show the same sky). An assistant building for a real home
copies the *shape* of a profile and designs for the hardware
actually in front of it.

## 1. The 7-inch HDMI panel (`seven-inch-panel`)

A 1024x600 7-inch HDMI panel, the size sold for Raspberry Pi
projects and small monitors, on a shelf or kitchen wall. This
is the main map: full density, every layer on (aircraft, rail,
runway finals, range rings), alerts as a band across the top
of the map. At 2 to 3 metres viewing distance the type floor
is 11 px; labels that cannot fit at that size are dropped,
never shrunk (guide ch. 7).

Drive it from the computer running the kit, as a second
monitor or a kiosk browser pointed at the player's frames, or
push frames to a small viewer device on the panel with the
http sink (`POST /image`; the protocol is in
`docs/display-targets.md`).

![The 7-inch panel frame](frames/seven-inch-panel.png)

## 2. The Pi companion (`pi-companion`)

A Raspberry Pi Zero class single-board computer (a Pi Zero 2
W is the current example; any board that can run a tiny image
viewer and join WiFi does) driving a 3.5-inch portrait HDMI
display on a desk. The Pi computes nothing for the system: it
receives pushed frames and shows them, which is why a board
that small is enough, and why it sips power doing it.

The profile is the lesson of guide ch. 7 in one object:
portrait by design, not a rotated landscape frame. Its own
framing (home near the top, 95 m/px), reduced density (at
most 5 labels, two lines per label), and alerts as a
full-screen card instead of a band, because a band on a
480x640 portrait screen would eat the map. Same sky as the
big panel, quieter composition.

![The Pi companion frame](frames/pi-companion.png)

## 3. The LED matrix (`led-matrix`)

A 24x32 blue LED matrix panel: 32 dots wide, 24 tall, one
colour. It cannot show a map at all, and that is its job in
the system: the ambient surface. It receives text lines, not
images (the `textfile` sink writes `frames/led-matrix.txt`):
the nearest aircraft first, two lines each (callsign, type,
altitude in hundreds of feet; then route or distance and
compass point), then the next departures for the home stops
as a marquee line. Its driver board scrolls or pages the
lines in a 3x5 pixel font. An empty sky says so ("NO FLIGHTS
/ SKY CLEAR"); a down feed says "FEED DOWN". It never guesses
to fill the dots.

`render_matrix_preview.py` in this directory draws one
instant of the panel from the actual lines file, in the same
3x5 font the driver uses:

![The LED matrix, one instant](frames/led-matrix.png)

## 4. The big screen (`big-screen`)

A 15-inch 1920x1080 panel on a mini PC that does nothing
else: the kiosk display (`modules/kiosk-display/`). Where the
Pi companion is a receiver inside a computer's normal life,
this machine has no other life. It boots into a graphical
session that is one browser showing the map, with no desktop
behind it and nothing to switch to; the map is the whole
screen, all the time, including when the sky is empty.

The profile is the shared-room design at room scale: role
`shared` (so the reduction applies: live traffic, a generic
home marker, no household stop names), full density at a
14 px type floor for a 4-metre viewing distance, and its own
framing at 33 m/px. Alerts are `none`. A screen that is
ambient furniture does not flash cards; the alert surfaces
are the ones people are actually looking at. It carries the
`info-panel` layer: at this size the panel explains the cool
aircraft of the moment (in the frame below, a light aircraft
low over the sector) and falls back to the sky context block
when nothing is cool, without naming anyone the registry
marks as an individual.

Delivery is the file sink plus the module's map server: the
player writes `frames/big-screen.png`, the server publishes
that one file read-only, and the kiosk browser crossfades to
each new frame. Rendering can live on this machine or on the
home's always-on machine; the profile does not change either
way, only the server's address does.

![The big screen frame](frames/big-screen.png)

## Adapting these

- Any HDMI display works in place of either panel: measure
  its real resolution, set `width_px`/`height_px`, and design
  the profile for its size and orientation. A 10-inch
  1280x800 panel is a `seven-inch-panel` with different
  numbers, not a new idea.
- A tablet or an old phone is a surface too: give it a file or
  http sink and a profile at its real resolution.
- The matrix's lines contract is the portable part. Any
  microcontroller-driven dot matrix, VFD, or e-paper ticker
  that can consume short text lines can be this surface; the
  profile's `width_px`/`height_px` describe its dot field so
  the player's budgets stay honest.
- Shared-room versions of any of these: set `shared_room:
  true` and the home board's personal detail is reduced, per
  guide ch. 7.

## Running this example

From the repo root:

```sh
PYTHONPATH=src python3 -m flights.poller --config examples/surfaces/config.yaml --once
PYTHONPATH=src python3 -m render.basemap --config examples/surfaces/config.yaml --kind sky
PYTHONPATH=src python3 -m transit.server --config examples/surfaces/config.yaml &
PYTHONPATH=src python3 -m display.player --config examples/surfaces/config.yaml --once
python3 examples/surfaces/render_matrix_preview.py
```

The player run writes all four surfaces at once: three PNG
frames and the matrix lines file. That is the system working
as designed: one data layer, four designs.
