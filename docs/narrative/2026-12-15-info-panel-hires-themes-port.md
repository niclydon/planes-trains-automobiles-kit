# The info panel, hi-res, and themes port

The first release and the enrichment port gave the kit the data
layer: positions, routes, operator identity, and the airport
context block. What the reference system grew next was a way of
*reading* that data on the big screen: a panel that explains the
one aircraft worth explaining, rendered at the panel's real
resolution, under a colour scheme that follows the time of day.
This port brings those three pieces - the info panel, the
hi-res discipline, and the day/night themes - to the kit,
generalized the way the earlier ports were: the design and the
mechanism, with none of the reference home in it.

## The audit first

Not all of it was missing, and the port only ports what was:

- **The context block was already here.** `flights/context.py`
  (weather, derived runway flow, NAS status, NWS alerts) came
  over with the enrichment port. What was missing was everything
  that *consumes* it on the map: the blurbs, the panel, and the
  theme decision that reads its weather.
- **Hi-res was mostly architecture already.** The kit renderer
  has always drawn at exactly the surface's pixel size, with
  sizes scaled from the 600-line reference height and basemaps
  built at the surface's exact size. What was missing was the
  last piece of the reference system's hi-res fix: the chip icon
  tile was capped at 44 px whatever the frame's scale, so a
  native 1920x1080 frame carried reference-size tiles. The cap
  now scales with the frame (79 px at 1080 lines), bounded by
  the shipped icons' 140 px native art so a tile is never
  upscaled past its source.
- **The panel and the themes were genuinely absent.** No
  blurbs module, no spotlight, no day/night decision anywhere
  in the tree.

## The info panel

`flights/blurbs.py` builds a dossier per cool aircraft - the
alerting set, merged onto the aircraft rows exactly the way
`display/cards.py` builds the sky card - from three tiers of
fact: the curated operators file and FAA registry (tier 0, via
the poller's enrichment), the state row plus caller-supplied
track and pass-ledger aggregates (tier 1), and offline operator
pre-research (tier 2, below). A deterministic composer turns
the dossier into a 2-3 sentence blurb. It can only say what the
dossier says; a thin dossier makes a short blurb, never an
invented one.

Two rules from the reference system are load-bearing and came
over unchanged:

- **The individual-owner privacy rule.** When the registry row
  marks the registrant as an individual and no operator role is
  curated, the dossier drops the name entirely and the blurb
  talks about the airplane and its behaviour. The name never
  reaches the panel, the stat line, or the polish layer.
- **Polish is optional and gated.** A configured local model
  endpoint (off by default; the kit ships no endpoint) may
  rewrite a draft for flow, but only from the dossier's fact
  list, and a deterministic validator checks every number (with
  its unit context), name, and role word in the rewrite against
  those facts before it is used. Any failure serves the draft.
  The draft is always complete without polish - and without
  stories.

`flights/operator_stories.py` is the tier-2 governor: research
done offline, in a session with web access, landing as a JSON
file the builder owns. A story is served only when its entry is
verified, every claim carries provenance (source name, URL,
retrieved date, per-source status) and a confidence, and the
research is fresh (180 days by default). Thin or unresearched
operators are recorded as thin/absent with the reason on file;
absent stays absent. The shipped
`operator_stories.example.json` is example data - a fictional
operator showing the schema, its provenance pointing at
example.org so nobody mistakes it for research.

`render/panel.py` draws the panel at the map's top right on
surfaces carrying the `info-panel` layer: the spotlight entry
(tail and type, operator line, blurb, stat line, and the
carrier-logo and type-icon tiles at their large native sizes),
rotating through the cool set every 40 seconds, or - when
nothing is cool - the sky context block. Sizes author at the
1080-line reference and scale by the surface's height. Below
1100x550 the panel does not draw: on a small surface it crowds
out the map it annotates, which is why the reference system's
1024x600 surface deliberately never got one.

## The themes

`render/themes.py` carries two complete palettes, one layout.
`decide_theme()` picks per frame from that day's actual
sunrise/sunset for home (the NOAA approximation, stdlib only),
moved by how dark the home airport's sky is: a genuinely dark
storm can pick night at midday, twilight edges are weather-
sensitive, and the middle of the day and night are firm. The
decision returns its inputs as a why string, so a wrong theme
is diagnosable from the log. Weather may only move the switch
when it is fresh - the context block serves its last good cache
marked stale on a failed refresh, and a stale storm reading
must not force the night theme at midday indefinitely.

Basemaps grade with the theme: a luminance-ramp navy grade for
night, a gentle paper-light grade for day, computed with
Pillow only and cached per theme by the player. The player
wires it together under `display.theme`: `night` (the shipped
dark scheme, and the default when unset), `day`, or `auto`.

## Generalization

Home's coordinates, timezone, and airport come from the config;
the sector and the cool rules were already the builder's. The
reference system's operator dossiers - real research about real
operators near a real home - stayed behind: the kit ships the
governance and an example file, and each builder's stories are
their own research about their own sky. No estate coordinates,
names, or live state files are in this port; the privacy scan
and the test suite both run clean (202 tests, up from 158).
