# Surface modules

The kit is a framework: data in, data available, visuals out
for whatever surface a home happens to have. A **module** is
the receiver half of one hardware class: the small program
that runs on (or for) a display and speaks one of the kit's
output contracts, so the surface becomes wiring instead of
development. The kit side never changes per module; only the
surface profile in `config.yaml` names the sink that reaches
it.

## What a module is, exactly

A directory under `modules/` containing:

- the receiver code for one hardware class,
- a `README.md` stating the hardware it assumes, the kit
  contract it implements (HTTP display contract, text lines,
  or a watched file), the matching surface profile and sink
  configuration, and the one part the builder must adapt
  (there is always one: a resolution, a wiring, a pin map),
- behaviour that upholds the kit's honesty rules: a module
  displays what it is given, invents nothing, and if it has a
  waiting state, that state says so.

## The modules so far

| Module | Hardware | Contract | Status |
| --- | --- | --- | --- |
| `pi-viewer/` | Any Pi-class board + HDMI panel (7-inch 1024x600, 3.5-inch 480x640 portrait, a spare monitor) | HTTP display contract (`POST /image`, `/alert`, `/alert/clear`, `GET /status`) | Ready |
| `esp32-led-matrix/` | ESP32 + 32x24 monochrome LED matrix | Text lines (`POST /lines`, or poll a URL) | Ready; panel driver is a documented stub with the bench driver shipped |
| `kiosk-display/` | A whole display machine: any small Linux computer + a monitor that is its only job (the reference build is a 15-inch 1920x1080 panel on a mini PC) | A watched file, published read-only by the module's two-route map server (`GET /`, `GET /map.png`) to a kiosk browser session that shows nothing else | Ready; its profile is `big-screen` in `examples/surfaces/` |

The list grows the way the surfaces do: when a new display
class gets a working reference build, its module lands here
with the profile that designs for it. Planned entries are
named as planned and ship nothing until the build is real.

## Adding a module

1. Build the reference surface first, against a profile in a
   real (or the fictional example) config, until guide ch. 11's
   acceptance checks pass for it.
2. Extract the receiver half into `modules/<name>/` with
   everything hardware-specific isolated in one clearly marked
   place.
3. Write its README to the shape above. State what it cannot
   do.
4. Run `scripts/privacy_scan.sh`; modules ship no locations,
   no credentials, no network names from anyone's home.
