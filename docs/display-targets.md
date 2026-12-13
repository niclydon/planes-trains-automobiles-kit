# Display targets

A surface profile (AGENT_GUIDE.md ch. 7) describes a display.
Its `sink` describes how rendered frames reach that display.
This file is the delivery reference: the three sink types, the
HTTP device contract in full, and notes for the display classes
builders actually use.

One rule governs everything here: the player renders at exactly
the profile's pixel size and never rescales or rotates a frame
to fit a device. If a panel is mounted the other way up, the
answer is a second profile designed for that orientation, not a
rotated frame. The player checks an HTTP device's reported size
once at startup and logs a warning when it disagrees with the
profile; rendering continues at the profile size either way.

## The file sink (start here)

```yaml
sink: {type: file, path: "frames/kitchen-panel.png"}
```

- The player writes each frame to the path, atomically (a temp
  file plus rename), so whatever reads the file never sees a
  half-written PNG. Relative paths resolve against the folder
  holding config.yaml. With no path given, the default is
  `frames/<surface-name>.png`.
- Anything that can show a PNG can be the display: a kiosk
  browser refreshing the file, a photo frame app watching a
  folder, a synced folder on another machine, an e-ink driver
  that polls for changes.
- This is also the zero-hardware way to try the kit: run the
  player with `--once`, open the PNG, and look at your sky.
- Alert behaviour: `card` alerts are pushed as frames like any
  other. The HTTP-only alert channel (below) does not exist
  here, so `page` surfaces on a file sink fall back to pushing
  the alert card as a frame.

## The HTTP sink (a small display device on your network)

```yaml
sink: {type: http, url: "http://192.0.2.50:8080"}
```

The device is any small computer or panel controller on the
local network that serves four endpoints. This is the whole
contract; a device that implements it can carry any surface.

### POST /image

- Body: one PNG, exactly the surface's pixel size.
- Meaning: replace the frame you are showing with this one.
- Response: any 2xx. The player logs failures and moves on; a
  dead display never stops the other surfaces.

### POST /alert

- Body: one PNG, the alert card.
- Meaning: show this instead of the current frame, on your
  alert channel if you have one (a second screen state, an
  overlay, a backlight change). The player posts an alert when
  a surface with `alerts: page` sees a new alert, and holds it
  for 45 s.
- Response: any 2xx. If the POST fails or the device has no
  alert channel, the player falls back to pushing the card
  through POST /image.

### POST /alert/clear

- Body: empty.
- Meaning: dismiss the alert frame and return to the normal
  frame. The player sends this when the alert hold expires.

### GET /status

- Response: JSON, at minimum `{"width": 1024, "height": 600}`.
- The player reads it once at startup. If the reported size
  differs from the profile, it logs a warning naming both sizes
  and keeps rendering at the profile size. Extra fields are
  ignored, so a device may report brightness, temperature, or
  anything else it likes.

Notes for device builders:

- Timeouts: the player uses a 10 s timeout per request
  (overridable per surface with `timeout_s` in the sink dict).
  Answer promptly; render later if you must.
- The player is the only client you need to serve. There is no
  authentication on this contract because it is a home LAN
  protocol between two of the user's own devices; do not expose
  it to the internet.
- A Pi-class computer driving an HDMI panel, running a tiny
  fullscreen image viewer behind these endpoints, is the
  reference device. The same contract suits a microcontroller
  panel that accepts pushed frames.

## The textfile sink (LED matrices and character displays)

```yaml
sink: {type: textfile, path: "frames/ticker.txt"}
```

- For surfaces that show lines, not images: LED matrices, small
  character LCDs, text-only e-ink strips. The profile for such a
  surface uses role `ambient` and a colour mode like `mono-blue`
  or `mono`.
- The player writes the reduced text lines from
  `src/render/matrix.py`, atomically, one line per row: nearest
  aircraft as two short lines each (callsign, type, altitude in
  hundreds of feet; then route codes, distance, compass point),
  then one line per departure-board stop. An empty sky writes
  `NO FLIGHTS` / `SKY CLEAR`; a down feed writes `FEED DOWN`.
  Nothing is invented to fill the space.
- Your matrix driver polls the file and scrolls or pages it.
  Line length is your hardware's problem to clip; the reduction
  keeps lines short but does not know your column count.
- Ambient surfaces ignore show requests and alerts in `map`
  form; give a ticker `alerts: none` unless your driver does
  something meaningful with a pushed card (it cannot: there is
  no image channel).

## E-ink panels

- Use colour mode `eink-grey`: a light scheme (white ground,
  dark ink) with every colour quantised to four grey levels,
  which is what most e-ink panels reproduce honestly.
- E-ink refreshes slowly and ghosts on partial updates. Design
  for it: density `minimal` or `codes-only`, few labels, and a
  slow push cadence (`display.push_interval_s` is global, so an
  e-ink surface usually wants its own player run or a file sink
  whose driver refreshes on its own schedule).
- The board and the sky both render fine in eink-grey; the map's
  fine detail does not survive quantisation, which is exactly
  why the density ladder exists. Where an e-ink surface sits on
  the ladder is a ch. 7 conversation with the human, not a
  default.
- Never shrink type to fit more on e-ink. The type floor
  (`min_type_px`) applies with the same force; labels drop
  instead.

## Portrait panels

- A portrait panel gets a portrait profile: `width_px` less
  than `height_px`, `orientation: portrait`, and its own
  framing (its own `frame.home_pixel` and
  `frame.metres_per_pixel`). The portrait frame is a different
  composition of the same sky, usually tighter and centred
  differently, designed for the tall glass.
- The profile validator refuses a profile whose stated
  orientation disagrees with its dimensions. That refusal is
  the kit declining to pretend a rotated landscape frame is a
  portrait design.
- The player never rotates. If a device reports portrait
  dimensions against a landscape profile on /status, you get
  the startup warning and a landscape frame. Fix the profile,
  not the frame.
- The worked example's desk panel (480x640, reduced density,
  card alerts) is the reference portrait design; see
  examples/seattle-beacon-hill/.

## Shared-room displays

- A TV or panel other people see gets role `shared` (or
  `shared_room: true` on any role). The renderers apply the
  shared-room reduction: the sky shows live traffic with a
  generic home marker, and the departure board drops the
  household's own stop labels, showing routes and times without
  naming the stop outside your door.
- Delivery is the same file or HTTP sink as any other surface.
  The reduction is a rendering property, not a delivery one, so
  no sink needs to know the room is shared.
