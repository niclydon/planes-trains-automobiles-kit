# The glyph library

Top-down glyphs for the layered page's moving layer
(`../../display/layered.html`). The
planes, trains, helicopters and boats on the map ARE the
markers: each target is drawn as its glyph, rotated to the
target's heading. There are no chips and no arrow markers in
the moving layer any more.

## Layout

- `<name>-day.png` / `<name>-night.png` - the served variants
  of each glyph: dark ink with a light halo for the day
  basemap, light ink with a dark halo for the night basemap.
  The halo is baked in; it is what keeps the glyph readable
  over mid-tone map areas in both themes. All glyphs share one
  160 px canvas, centre anchor, nose up (after the recorded
  heading correction).
- `glyphs.json` - the manifest: for each glyph its two files,
  display size (px on the 1920x1080 frame) and measured
  heading correction; a `categories` map from feed category to
  glyph; and `fallbacks` for unknown categories. The page
  resolves category -> glyph from the manifest only, so a new
  glyph needs no page code changes.
- `raw/` - the generated source art (contact sheets and single
  images) the library was cut from, kept so any glyph can be
  rebuilt or re-measured.
- `build_glyph.py` - the pipeline (below).

## Class merges (decided on the at-size proof frames)

Fewer, unmistakable glyphs beat a full taxonomy nobody can
read at 40 px; type identity lives in the spotlight panel
(side-profile icon, carrier logo, full type description).

- Helicopters: ONE glyph (`helicopter`). Top-down, light /
  twin / heavy rotors are the same disc-and-boom silhouette;
  `heli-light`, `heli-twin` and `heli-heavy` all map to it.
  Role is carried by the accent ring (amber for helicopters,
  red for MEDEVAC, blue for POLICE), not by the glyph.
- General aviation: ONE glyph (`ga-prop`). High-wing and
  low-wing singles do not separate at 40 px (checked on both
  basemaps at display size); `ga-highwing` and `ga-lowwing`
  both map to it.
- Kept separate because they DO read at size: narrowbody vs
  widebody (fuselage girth), regional jet (T-tail, tail
  engines), bizjet large vs light (size and sweep), twin-prop
  (two prop discs), seaplane (twin floats), the per-line
  train glyphs (below), vessel vs motorboat vs sailboat.

## Line-coloured trains

Trains are coloured by line: the glyph itself carries the
line colour, not just the disc under it. `../build_line_glyphs.py`
repaints the two train masters (the subway and commuter-rail
silhouettes cut by the pipeline) in each colour of a colour map
you supply, and derives both theme variants with the library's
halo treatment (pale halo on the day ground, dark halo at
night; night body colours are brightened shades of the same
hues so they hold up on the dark basemap). The seven train
glyphs shipped here are one agency's worked example (a subway
network whose lines print red, orange, blue, green and silver,
plus a purple commuter-rail network and a neutral unknown);
rebuild them for your own agency with your own colour map and
they register under your own slugs. A train whose line has no
colour keeps the standard neutral ink. The feed decides the
colour: `display/layered_feed.py`'s train_style resolves each
vehicle's line from your config's `transit.line_styles` to a
glyph category plus the RGB the page tints the marker disc
with. Re-run the builder after any master change; it rewrites
the train glyphs and their manifest entries in place.

## Line-coloured trains

`../build_line_glyphs.py` repaints the two train masters in
an agency's line colours from a JSON colour map (slug ->
{color, master, label}) and registers each tint as
`train-<slug>` in the manifest, so a feed that resolves line
styles (config `transit.line_styles`) can put every train in
its line's colour. The seven train glyphs shipped here were
built that way from one agency's published colours and are
the worked example; `examples/line-colors.example.json`
builds an eighth. A slug named `unknown` gets the neutral
ink: a train whose line is not known must not borrow a
colour.

## Adding a glyph (the repeatable process)

The pipeline script needs numpy and Pillow; the served PNGs
need nothing - the page loads them as plain images.

1. Print the generation template:
   `python3 build_glyph.py --prompt-only`
   It prints the exact single-subject and contact-sheet
   prompts the library was built with. Substitute the new
   subject's plain-language description.
2. Generate the art with your image-generation tool using that
   prompt (a 2x3 contact sheet for a batch, a single image
   for one glyph) and save it under `raw/`.
3. Build and register:
   `python3 build_glyph.py --category <feed-category>
     --sheet raw/<sheet>.webp --cell R,C --size <px>
     --subject "<description>" [--kind aircraft|helicopter|
     train|vessel|sailboat|marker] [--glyph <name>]`
   or `--input raw/<single>.webp` instead of `--sheet/--cell`.
   The script keys the subject out of its flat background,
   normalizes it onto the shared canvas, measures the heading
   correction (mirror-symmetry alignment, then a per-kind
   nose test), derives both theme variants with their halos,
   and registers the manifest entry.
4. Sanity-check the printed correction: the generator draws
   nose-up, so anything beyond a few degrees means the nose
   test misread the silhouette (it did for bizjet-light: blunt
   nose, small tailplane). Rerun with `--flip` when the nose
   call is backwards, and say so in `--subject`.
5. To map an extra feed category onto an existing glyph
   (a merge), run with `--map-only`:
   `python3 build_glyph.py --category heli-twin --glyph helicopter --map-only`
6. Verify at size before shipping: composite the new glyph at
   its display size over crops of both real basemaps
   (your baked day and night basemaps) and look at it. Generation-size art proves nothing.

The pipeline was proven end-to-end on the `seaplane` glyph:
generated as a single image from the template, built with
`--input raw/seaplane.webp`, registered, and served with no
page changes.

## Heading corrections

Measured per glyph by `build_glyph.py` and recorded in
`glyphs.json`. The measurement rotates the keyed silhouette to
mirror symmetry about the vertical axis (1 deg search, 0.25
deg refine), then decides which end is the nose by kind:
aircraft by stabilizer-bar width ratio at the ends,
helicopters by end mass (cabin/disc vs boom), vessels and
trains by bow taper. The method was calibrated on synthetic
shapes drawn at known bearings (0/25/-15/170/195 deg aircraft,
0/30/180 deg vessel): every correction came back within
0.25 deg. The page rotates each glyph by
`heading + heading_correction_deg`.
