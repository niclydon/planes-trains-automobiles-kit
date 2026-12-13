# Module: pi-viewer (any Pi-class board + HDMI panel)

The receiver half of an HTTP-pushed surface. The kit's player
renders frames for your panel's profile and pushes them here;
this module puts them on the glass. It knows nothing about
aircraft or trains, which is why one module serves every
panel: only the profile (in the kit's config) changes.

## Hardware

- A Raspberry Pi Zero 2 W, Pi 3/4/5, or any small Linux board
  with HDMI out and WiFi or Ethernet.
- Any HDMI panel the profile describes: a 7-inch 1024x600
  panel, a 3.5-inch 480x640 portrait display, a spare monitor.
  The examples in `examples/surfaces/` are designed for the
  first two.

## Install

```sh
pip install pillow pygame
python3 viewer.py --port 8080 --width 1024 --height 600
```

`--width`/`--height` must match the surface profile's
`width_px`/`height_px`; frames arrive already rendered at
that size. The viewer opens fullscreen and hides the cursor
automatically.

Run it at boot with systemd:

```ini
[Unit]
Description=Overhead pi-viewer
After=network-online.target

[Service]
ExecStart=/usr/bin/python3 /home/pi/viewer.py --port 8080 --width 1024 --height 600
Restart=always
User=pi

[Install]
WantedBy=default.target
```

## Wire it to the kit

In the kit's `config.yaml`, the surface's sink points at the
viewer:

```yaml
sink: {type: http, url: "http://panel.local:8080"}
```

The player then pushes `POST /image` on every frame,
`POST /alert` when the surface's alert mode is `page`, and
`POST /alert/clear` when the alert passes. `GET /status`
reports the last frame time and frame count; the kit's
acceptance checks (guide ch. 11) use it to prove the surface
is alive.

## Behaviour

- A frame stays up until the next one arrives. If the player
  stops, the last true frame stays; the module never invents
  a filler image. (The frames themselves carry feed state: a
  down feed renders as a FEED DOWN band upstream.)
- An alert card replaces the frame for its hold time, then
  the current frame returns.
- Headless test mode: `--no-display` decodes frames and
  answers `/status` without touching a screen, for bench
  checks before the panel is mounted.
