#!/usr/bin/env python3
"""build_glyph.py - the glyph pipeline for the layered page.

Turns one raw generated silhouette into a served glyph: key the
flat background out to alpha, normalize onto the library canvas,
measure the nose direction and record the heading correction,
paint the day (dark ink) and night (light ink) variants with
their baked contrasting halos, and register the glyph in
glyphs.json. The layered page resolves feed categories to glyphs
through that manifest, so a glyph built here is servable with no
page code changes.

Generation itself is an image-generation step done OUTSIDE this
script, with the exact prompt template printed by --prompt-only
(the library was built with it; consistency lives in the
template, not in any one model). The raw art is a solid dark
silhouette of one subject in strict top-down plan view, nose
pointing up, on a flat light background - either a single image
(--input) or one cell of a contact sheet (--sheet with --cell
ROW,COL and --grid ROWSxCOLS, 1-based; the library's own raws in
raw/ are 2x3 sheets).

Heading correction: the silhouette's principal axis comes from
its second moments; the nose end is chosen by kind - for
aircraft and helicopters the widest cross-section (the wing /
rotor disc) sits in the nose half of the airframe, for vessels
and trains the nose/bow end tapers where the stern end is blunt.
The recorded heading_correction_deg is what the page ADDS to a
target's heading before rotating the glyph (the glyph is drawn
nose-up at rotation 0). Generation is not perfectly nose-up, so
the correction is measured, never assumed; --flip overrides a
nose call the heuristics got wrong, and every shipped glyph's
correction is verified visually on the proof frames (see
README.md in this directory).

Run from anywhere; paths resolve against this script's dir.
    python3 build_glyph.py --category seaplane --kind aircraft \
        --input raw/seaplane.webp --size 42 \
        --subject "floatplane on twin floats"
    python3 build_glyph.py --category heli-twin --glyph helicopter \
        --map-only        # register a category onto an existing glyph
    python3 build_glyph.py --prompt-only --description "a crop duster"
"""
import argparse
import json
import os
import sys

import numpy as np
from PIL import Image, ImageFilter

HERE = os.path.dirname(os.path.abspath(__file__))
MANIFEST = os.path.join(HERE, "glyphs.json")
CANVAS = 160            # served glyph canvas, px (page scales to size_px)
SUBJECT = 136           # longest subject side on the canvas, px
HALO_PX = 11            # MaxFilter size for the halo dilation (odd)
DAY_BODY = (20, 30, 42)
DAY_HALO = (250, 252, 255)
NIGHT_BODY = (236, 243, 250)
NIGHT_HALO = (5, 9, 15)
HALO_ALPHA = 0.95

PROMPT_TEMPLATE = (
    "One single flat black silhouette icon centered on a pure white "
    "background: {description}, seen in strict top-down plan view "
    "from directly above, nose pointing straight up, solid black "
    "flat vector silhouette, no shading, no gray, no text. Generous "
    "white space around the silhouette."
)
SHEET_PROMPT_TEMPLATE = (
    "A contact sheet in a {rows} row by {cols} column grid of "
    "separate flat black silhouette icons on a pure white "
    "background. Each cell contains exactly one subject seen in "
    "strict top-down plan view from directly above, nose pointing "
    "straight up toward the top of its cell, drawn as a solid black "
    "flat vector silhouette, no shading, no gray, no text, no "
    "labels, no borders, generous white space around each "
    "silhouette inside its cell. Subjects, in row-major order: "
    "{subjects}"
)


# ------------------------------------------------------------ manifest
def load_manifest():
    if os.path.exists(MANIFEST):
        with open(MANIFEST) as f:
            return json.load(f)
    return {"version": 1, "canvas": CANVAS, "anchor": [0.5, 0.5],
            "glyphs": {}, "categories": {},
            "fallbacks": {"aircraft": "aircraft-generic",
                          "helicopter": "helicopter",
                          "train": "train-cr",
                          "vessel": "vessel",
                          "unknown": "unknown"}}


def save_manifest(m):
    with open(MANIFEST, "w") as f:
        json.dump(m, f, indent=1, sort_keys=True)
        f.write("\n")


# ------------------------------------------------------------ key-out
def cell_image(path, cell, grid):
    im = Image.open(path).convert("RGB")
    if cell is None:
        return im
    rows, cols = grid
    r, c = cell
    w, h = im.size
    return im.crop((int((c - 1) * w / cols), int((r - 1) * h / rows),
                    int(c * w / cols), int(r * h / rows)))


def key_alpha(im):
    """Alpha (float 0..1) from distance to the background colour,
    estimated from the image corners. Flat near-white background
    and near-black ink make this a wide, safe margin."""
    a = np.asarray(im).astype(np.float32)
    h, w, _ = a.shape
    p = max(4, min(h, w) // 20)
    corners = np.concatenate([
        a[:p, :p].reshape(-1, 3), a[:p, -p:].reshape(-1, 3),
        a[-p:, :p].reshape(-1, 3), a[-p:, -p:].reshape(-1, 3)])
    bg = np.median(corners, axis=0)
    dist = np.abs(a - bg).max(axis=2)
    alpha = np.clip((dist - 26.0) / 70.0, 0.0, 1.0)
    alpha[alpha < 0.06] = 0.0
    return alpha


def normalize(alpha):
    """Crop to the subject bbox and scale onto the CANVAS with the
    longest side at SUBJECT px, centred. Returns a float array."""
    ys, xs = np.nonzero(alpha > 0.3)
    if len(xs) == 0:
        raise SystemExit("no subject found (key-out came back empty)")
    x0, x1, y0, y1 = xs.min(), xs.max(), ys.min(), ys.max()
    pad = int(0.02 * max(x1 - x0, y1 - y0)) + 1
    x0 = max(0, x0 - pad); y0 = max(0, y0 - pad)
    x1 = min(alpha.shape[1] - 1, x1 + pad)
    y1 = min(alpha.shape[0] - 1, y1 + pad)
    crop = alpha[y0:y1 + 1, x0:x1 + 1]
    im = Image.fromarray((crop * 255).astype(np.uint8), "L")
    scale = SUBJECT / max(im.size)
    im = im.resize((max(1, round(im.size[0] * scale)),
                    max(1, round(im.size[1] * scale))),
                   Image.LANCZOS)
    out = Image.new("L", (CANVAS, CANVAS), 0)
    out.paste(im, ((CANVAS - im.size[0]) // 2,
                   (CANVAS - im.size[1]) // 2))
    return np.asarray(out).astype(np.float32) / 255.0


# ------------------------------------------------------------ heading
def _rotate_alpha(alpha, deg):
    """Rotate an alpha array by deg CLOCKWISE on screen (screen
    coords: x right, y down; bearings are clockwise from up, so
    this is a rotation by a positive bearing). Bilinear sample."""
    h, w = alpha.shape
    cy, cx = (h - 1) / 2.0, (w - 1) / 2.0
    t = np.radians(deg)
    yy, xx = np.mgrid[0:h, 0:w]
    dx, dy = xx - cx, yy - cy
    # dest pixel (dx, dy) shows the source pixel that a clockwise
    # rotation by deg moves there: source = R(-deg) . dest
    sx = cx + dx * np.cos(t) + dy * np.sin(t)
    sy = cy - dx * np.sin(t) + dy * np.cos(t)
    x0 = np.floor(sx).astype(int); y0 = np.floor(sy).astype(int)
    fx = sx - x0; fy = sy - y0
    out = np.zeros_like(alpha)
    for ox, oy, wt in ((0, 0, (1 - fx) * (1 - fy)),
                       (1, 0, fx * (1 - fy)),
                       (0, 1, (1 - fx) * fy),
                       (1, 1, fx * fy)):
        xi = np.clip(x0 + ox, 0, w - 1)
        yi = np.clip(y0 + oy, 0, h - 1)
        out += alpha[yi, xi] * wt
    return out


def _symmetry(alpha):
    m = alpha > 0.5
    if m.sum() < 50:
        return 0.0
    flip = m[:, ::-1]
    inter = (m & flip).sum()
    union = (m | flip).sum()
    return inter / union if union else 0.0


def _width_profile(alpha):
    """Row widths of the mask, top to bottom (the subject is
    axis-aligned vertical when this is called)."""
    m = alpha > 0.5
    widths = np.zeros(m.shape[0])
    for i in range(m.shape[0]):
        xs = np.nonzero(m[i])[0]
        if len(xs):
            widths[i] = xs.max() - xs.min() + 1
    rows = np.nonzero(widths > 0)[0]
    if len(rows) == 0:
        return widths, 0, 0
    return widths, rows.min(), rows.max()


def _nose_is_up(alpha, kind):
    """On an axis-aligned mask, decide whether the nose is the
    TOP end, by kind-specific silhouette evidence:
      aircraft:    the tail end carries a horizontal stabilizer -
                   width 10% from the tail tip vs 22% from it
                   jumps (the bar), while the nose tapers
                   monotonically (ratio < 1). Smaller ratio = nose.
      helicopter:  the tail boom end is long and thin - the mean
                   width over the last 30% at the nose end (cabin
                   + rotor disc) dwarfs the boom end's.
      vessel/train: the bow/nose end tapers to a point, the stern
                   end is blunt - width 5% from the tip decides.
    """
    widths, top, bot = _width_profile(alpha)
    length = bot - top
    if length < 20:
        return True

    def width_at(frac_from_top):
        i = int(round(top + frac_from_top * length))
        lo = max(top, i - 1); hi = min(bot, i + 1)
        return widths[lo:hi + 1].max()

    def width_max(lo_frac, hi_frac):
        a = int(round(top + lo_frac * length))
        b = int(round(top + hi_frac * length))
        seg = widths[a:b + 1]
        return seg.max() if len(seg) else 0.0

    def mean_end(frac, from_top):
        if from_top:
            seg = widths[top:int(top + frac * length) + 1]
        else:
            seg = widths[int(bot - frac * length):bot + 1]
        seg = seg[seg > 0]
        return seg.mean() if len(seg) else 0.0

    if kind == "aircraft":
        def ratio(from_top):
            if from_top:
                a, b = width_max(0.0, 0.12), width_at(0.22)
            else:
                a, b = width_max(0.88, 1.0), width_at(0.78)
            return a / b if b else 1.0
        return ratio(True) <= ratio(False)
    if kind == "helicopter":
        return mean_end(0.30, True) >= mean_end(0.30, False)
    return width_at(0.05) <= width_at(0.95)


def measure_correction(alpha, kind):
    """Heading correction (deg) to ADD to a target heading so the
    glyph's nose points along it. The generation is near nose-up
    by construction, so: find the small rotation that makes the
    silhouette mirror-symmetric about the vertical axis (bilateral
    symmetry is the one property every subject here has), then
    decide which end of the aligned axis is the nose by kind.
    Works for span-dominant subjects (prop discs, rotor discs)
    where a principal-axis fit picks the wrong axis."""
    if kind == "marker":
        return 0.0
    best = (0.0, 0.0)                       # (symmetry, bearing)
    for cand in range(-35, 36):
        s = _symmetry(_rotate_alpha(alpha, -float(cand)))
        if s > best[0]:
            best = (s, float(cand))
    base = best[1]
    for cand in np.arange(base - 1.0, base + 1.01, 0.25):
        s = _symmetry(_rotate_alpha(alpha, -float(cand)))
        if s > best[0]:
            best = (s, float(cand))
    bearing = best[1]
    aligned = _rotate_alpha(alpha, -bearing)
    if not _nose_is_up(aligned, kind):
        bearing += 180.0
    corr = -bearing
    corr = (corr + 180.0) % 360.0 - 180.0
    return round(float(corr), 1)
# ------------------------------------------------------------ variants
def paint(alpha, body_rgb, halo_rgb):
    soft = Image.fromarray((alpha * 255).astype(np.uint8), "L")
    halo_a = soft.filter(ImageFilter.MaxFilter(HALO_PX))
    halo_arr = np.asarray(halo_a).astype(np.float32) / 255.0
    ring = np.clip(halo_arr - alpha, 0.0, 1.0) * HALO_ALPHA
    halo = Image.new("RGBA", (CANVAS, CANVAS), halo_rgb + (0,))
    halo.putalpha(Image.fromarray((ring * 255).astype(np.uint8), "L"))
    body = Image.new("RGBA", (CANVAS, CANVAS), body_rgb + (0,))
    body.putalpha(soft)
    return Image.alpha_composite(halo, body)


# ------------------------------------------------------------ main
def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--category", help="feed category to register")
    ap.add_argument("--glyph", help="physical glyph name "
                    "(default: same as --category)")
    ap.add_argument("--kind", default="aircraft",
                    choices=["aircraft", "helicopter", "train",
                             "vessel", "sailboat", "marker"])
    ap.add_argument("--input", help="raw single-subject image")
    ap.add_argument("--sheet", help="raw contact-sheet image")
    ap.add_argument("--cell", help="sheet cell ROW,COL (1-based)")
    ap.add_argument("--grid", default="2x3", help="sheet grid ROWSxCOLS")
    ap.add_argument("--size", type=int, default=44,
                    help="display size px at native 1920x1080")
    ap.add_argument("--subject", default="",
                    help="plain-language subject for the manifest")
    ap.add_argument("--description", default="",
                    help="subject text for --prompt-only")
    ap.add_argument("--flip", action="store_true",
                    help="override the measured nose end by 180 deg")
    ap.add_argument("--map-only", action="store_true",
                    help="only register --category onto --glyph")
    ap.add_argument("--prompt-only", action="store_true",
                    help="print the generation prompt template")
    args = ap.parse_args(argv)

    if args.prompt_only:
        print(PROMPT_TEMPLATE.format(
            description=args.description or "<the subject>"))
        print()
        print(SHEET_PROMPT_TEMPLATE.format(
            rows=2, cols=3, subjects="<subjects, row-major>"))
        return 0
    if not args.category:
        ap.error("--category is required")
    glyph = args.glyph or args.category
    man = load_manifest()

    if args.map_only:
        if glyph not in man["glyphs"]:
            raise SystemExit("no such glyph in manifest: " + glyph)
        man["categories"][args.category] = glyph
        save_manifest(man)
        print("mapped %s -> %s" % (args.category, glyph))
        return 0

    src = args.input or args.sheet
    if not src:
        ap.error("--input or --sheet is required (or --map-only)")
    if not os.path.isabs(src):
        src = os.path.join(HERE, src)
    cell = None
    grid = (2, 3)
    if args.sheet:
        if not args.cell:
            ap.error("--cell ROW,COL is required with --sheet")
        cell = tuple(int(v) for v in args.cell.split(","))
        grid = tuple(int(v) for v in args.grid.lower().split("x"))
    im = cell_image(src, cell, grid)
    alpha = normalize(key_alpha(im))
    corr = measure_correction(alpha, args.kind)
    if args.flip:
        corr = round((corr + 180.0 + 180.0) % 360.0 - 180.0, 1)
    day = paint(alpha, DAY_BODY, DAY_HALO)
    night = paint(alpha, NIGHT_BODY, NIGHT_HALO)
    day_path = os.path.join(HERE, glyph + "-day.png")
    night_path = os.path.join(HERE, glyph + "-night.png")
    day.save(day_path)
    night.save(night_path)
    man["glyphs"][glyph] = {
        "day": glyph + "-day.png",
        "night": glyph + "-night.png",
        "size_px": args.size,
        "heading_correction_deg": corr,
        "kind": args.kind,
        "subject": args.subject,
        "source": os.path.relpath(src, HERE) +
                  ((" cell %s" % args.cell) if args.cell else ""),
    }
    man["categories"][args.category] = glyph
    save_manifest(man)
    print("%s: correction %.1f deg, size %d px -> %s, %s" % (
        glyph, corr, args.size,
        os.path.basename(day_path), os.path.basename(night_path)))
    if abs(corr) > 45:
        print("WARNING: |correction| > 45 deg - check the nose call "
              "visually; rerun with --flip if it is backwards",
              file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
