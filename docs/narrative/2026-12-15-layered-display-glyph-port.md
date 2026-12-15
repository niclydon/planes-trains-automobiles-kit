# The layered display and the glyph library (2026-12-15)

The kit's renderers baked frames: a complete picture per
surface, pushed or written to a file. That model serves dumb
and pushed displays well and is still the only option for
them, but a surface with a real browser was receiving a
photograph of a map when it could have the map. This change
ports the reference deployment's second renderer - the
layered page - and the generated glyph library that is its
moving layer's vocabulary.

## What landed

- `src/render/glyphs/`: the top-down glyph library (16
  aircraft, vessel and train glyphs in day/night variants),
  its manifest, the raw master sheets, and `build_glyph.py`,
  the pipeline that cuts new glyphs from a drawn sheet -
  grid-cell extraction, a two-threshold chroma key that
  separates ink from anti-aliased edge, centroid registration,
  and a measured heading correction per glyph (the source art
  does not point true north; the manifest carries the fix).
  Classes that do not read distinctly at marker size share
  one glyph by design.
- `src/render/build_line_glyphs.py`: the generalized
  line-tint builder. The two train masters repainted in any
  agency's line colours from a JSON colour map, registered
  as `train-<slug>`; a night colour is derived by brightening
  toward white, and an `unknown` slug gets the neutral ink.
  The seven shipped train tints are one agency's published
  colours as the worked example; the example config builds
  an eighth (the 1 Line) from
  `examples/line-colors.example.json`.
- `src/display/layered_feed.py` + `layered_server.py` +
  `layered.html`: the living page. Same state file, same
  transit service, same blurbs panel as the baked player -
  one state, two surfaces. The motion model renders 3 s in
  the past and interpolates between bracketing fixes
  (harvested from MIT-licensed prior art, reimplemented);
  trains interpolate along their own line's polyline between
  the projections of two real fixes and hold past the newest
  one, with the drawn point snapped onto their own track
  inside a configurable radius. The drawn tracks carry their
  line's colour faint - mixed toward the theme's ground tone -
  from the same line-styles source that colours the trains.
  Labels are bare text placed by a priority pass; glyphs are
  never suppressed. A radar sweep with a deliberately slim
  phosphor trail and per-target blips rides over the top, and
  the static layer redraws itself every five seconds: in the
  reference deployment a composited kiosk canvas lost the
  once-drawn overlay for hours while traffic stayed live, so
  the layer now heals itself whatever the mechanism.
- Basemap: nothing new to build, and that is the point. The
  port's night ground is the kit's existing graded
  OpenStreetMap bake - one geography, two treatments - after
  the reference deployment tried a second, dark-native tile
  source for the night ground and retired it within the day:
  the problem it was solving was overlay legibility, not the
  ground, and two tile sources are two geographies for the
  overlays to disagree with. What the port does add is the
  pin: `tests/test_basemap_alignment.py` bakes with a fake
  tile source carrying a marked pixel at a known world
  position and asserts it lands where the shared projection
  puts it. In the reference deployment, an earlier bake's
  resampling displaced the geography ~285 px east and ~73 px
  south of its own projection metadata, invisibly, until a
  landmark check caught it; the kit's crop-and-resize bake
  was already correct, and now it is proven correct on every
  run.

## Not ported

- The estate's scanner-alert overlay: the kit has no scanner
  producer; the page's contract does not include it. A
  deployment that grows one can add a feed field and a card;
  the layered page's furniture code is where it would land.
- Vessels: the kit state carries none, so the feed emits an
  empty vessel list; the page's vessel layer (glyphs,
  labels, legend) is present and idle, ready for a state
  that grows the layer.

## Verification

Suite 231 (16 new: glyph manifest and tint integrity, the
builder against a copied library, the feed and geometry
shapes, the alignment pin). The smoke test now also boots
the layered server against the synthetic config and checks
the page, feed, geometry, graded night basemap and glyph
routes. Privacy scan clean (the generated airport place-name
index remains the documented exception, unchanged).
