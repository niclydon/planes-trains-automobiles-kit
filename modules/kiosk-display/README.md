# Module: kiosk-display (a screen that is only a screen)

The whole-machine form of a surface. Every other module is a
receiver that runs *inside* some computer's normal life; this
one takes the computer over. The display machine boots
straight into the sky map and shows nothing else, ever: no
desktop, no shell, no notifications, no cards. It is the
surface for the monitor that hangs in a shared room as ambient
furniture, the one nobody operates.

The split is the same one the rest of the kit uses. The kit's
player renders frames for the surface's profile and writes
them to a file sink. This module is everything after that
file: a tiny read-only server that publishes the latest frame,
and a graphical session on the display machine that is one
kiosk browser pointed at that server.

## Hardware

- A display machine whose only job is the screen: any small
  Linux computer (a mini PC, a spare laptop, a single-board
  computer) that can run Chromium under `cage`, with a monitor
  or TV attached. The reference build is a 15-inch 1920x1080
  panel on a mini PC; the class is any size, because the
  profile carries the size.
- The rendering machine can be the same computer (the common
  case: one small PC renders and displays) or a different one
  on the same LAN (the reference build renders on the home's
  always-on machine and displays on a separate box whose only
  job is the screen).

## What ships here

- `map_server.py` - serves exactly two routes on one port:
  `/` (the viewer page: black, the frame filling the viewport,
  crossfading to each new frame so refreshes never flash) and
  `/map.png` (the latest frame). Everything else is 404, there
  are no POST handlers, and before the first frame exists
  `/map.png` answers 503. It never lists a directory and never
  serves any other file.
- `map-server.service` - a systemd user unit that runs the
  server at login on the rendering machine.
- `kiosk-chromium` - the session's only client: waits for the
  map server, then execs Chromium in kiosk mode on the viewer
  page.
- `kiosk-display-session.service` - a systemd system unit for
  the display machine: `cage` on a dedicated VT running
  `kiosk-chromium` as a dedicated unprivileged user. There is
  no window manager and nothing else to switch to; restarting
  the service is the whole of display administration.

## Install

Rendering side (skip if the display machine also renders;
run the server there instead):

```sh
cp map-server.service ~/.config/systemd/user/
# edit the two paths in it first (see "Adapt", below)
systemctl --user enable --now map-server.service
```

Display side:

```sh
sudo cp kiosk-chromium /usr/local/bin/
sudo cp kiosk-display-session.service /etc/systemd/system/
sudo systemctl enable --now kiosk-display-session.service
```

Needs: Python 3 (server), `cage` and Chromium (display).
Debian names the browser package `chromium`; if your distro
calls it `chromium-browser`, that is the path in
`kiosk-chromium` to change.

## Wire it to the kit

The kiosk surface is a `shared` profile with a file sink, and
`alerts: none`: this screen never reacts, because there is
nothing on it to react with. From `examples/surfaces/`:

```yaml
- name: big-screen
  width_px: 1920
  height_px: 1080
  orientation: landscape
  color: full
  role: shared
  shared_room: true
  alerts: none
  sink: {type: file, path: "frames/big-screen.png"}
```

Point `map_server.py --frame` at the file that sink writes.
The player writes it atomically, so the server only ever
serves complete frames. Cadence is the player's
`display.push_interval_s`, as for every surface; the viewer
page polls every 10 s and crossfades, so the frame on the
glass is at most a poll plus a push behind the sky.

## Adapt (the parts that are yours)

- **The map server URL.** `KIOSK_MAP_URL` in `kiosk-chromium`
  defaults to `http://127.0.0.1:8097/` (same machine). Split
  builds set it to the rendering machine's server. This is
  the one value that names your network; it lives in the
  launcher, not in code.
- **The session user.** The session unit runs as a dedicated
  `kiosk` user; create it, or name your own account.
- **The paths in `map-server.service`** (checkout location
  and frame path).
- **The profile.** Resolution, framing, and density are the
  ch. 7 design conversation, as for every surface. The player
  never rescales: the browser fills the viewport with the
  frame, so a profile that disagrees with the panel's real
  pixels shows a stretched map, not an error. Match them.

## Behaviour

- Always on. The surface renders on the player's normal
  cadence whether or not anything is alerting; an empty sky
  renders as an empty sky. Nothing preempts the map: no alert
  band, no card channel, no show requests. Alerts belong to
  the household's other surfaces.
- If the player stops, the last true frame stays on the
  glass (the server keeps serving the file that exists). The
  frame carries its own render time, so a stuck frame is
  visibly stuck, never presented as live by anything in this
  module.
- If the display machine reboots, the session waits for the
  map server before opening the browser, and the viewer page
  starts black until the first frame answers 200.

## What it cannot do

- No interaction, no alerts, no cards, no second view. A
  screen someone needs to *use* wants the pi-viewer module
  or a desktop, not this.
- One surface per display machine: the session is the whole
  machine.
- No authentication on the map server, by the same reasoning
  as the HTTP display contract: it is a home LAN protocol
  between two of your own machines, serving a picture of the
  sky. Do not expose it to the internet.
