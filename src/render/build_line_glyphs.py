#!/usr/bin/env python3
"""build_line_glyphs.py - line-coloured train glyphs for any agency.

The train glyph itself takes the line colour, so a purple-line
train is purple and a red-line train is red. This builder
repaints the glyph library's two train masters (the subway
chain and the commuter-rail locomotive, cut by
glyphs/build_glyph.py) in each colour of a colour map and
registers the results in glyphs/glyphs.json under the category
train-<slug>, so the layered feed's per-line glyph categories
resolve with no page changes.

The colour map is a JSON file:

    {"red":    {"color": "#DA291C", "master": "subway",
                "label": "Red Line"},
     "cr":     {"color": "#80276C", "master": "commuter",
                "label": "Commuter Rail"},
     "1-line": {"color": "#00843D", "master": "subway",
                "label": "1 Line"}}

master is "subway" or "commuter" (which silhouette the line's
trains wear). label is documentation only. A night colour is
derived by brightening the day colour toward white, the same
day/night value shift the library's ink treatment makes - dark
blue and purple in particular would sink into the dark basemap
at their day values. Both variants keep build_glyph.paint's
halo (near-white by day, near-black by night), which is what
lets orange and silver read on both grounds. A slug named
"unknown" gets the library's neutral ink instead of a colour:
a train whose line is not known must not borrow one.

The seven train glyphs shipped in glyphs/ were built with this
script from one agency's published line colours (a subway
network in red/orange/blue/green/silver and a purple
commuter-rail network); they are a worked example, not a
prescription. Build your own with:

    python3 -m render.build_line_glyphs --colors my-lines.json

Re-run after any train master is rebuilt. Needs numpy and
Pillow, like the rest of the glyph pipeline; the runtime needs
neither - the page loads finished PNGs.
"""
import argparse
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "glyphs"))

import build_glyph as bg  # noqa: E402

GLYPHS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                          "glyphs")
GRID = (2, 3)
MASTERS = {"subway": (1, 1), "commuter": (1, 2)}
SIZE_PX = 46
NIGHT_BRIGHTEN = 0.28  # fraction of the way toward white


def hex_rgb(text):
    text = text.lstrip("#")
    if len(text) != 6:
        raise ValueError("colour must be #RRGGBB, got %r" % text)
    return tuple(int(text[i:i + 2], 16) for i in (0, 2, 4))


def brighten(rgb, frac=NIGHT_BRIGHTEN):
    return tuple(round(c + (255 - c) * frac) for c in rgb)


def build(colors, glyphs_dir=GLYPHS_DIR):
    """Tint the masters per the colour map and register them.

    Returns the list of glyph names written. The masters' alpha
    and heading corrections come from the pipeline and the
    existing manifest, exactly as the shipped set was built.
    Operates entirely inside glyphs_dir (its manifest, its raw
    sheet), so a copy of the library can be built against.
    """
    bg.MANIFEST = os.path.join(glyphs_dir, "glyphs.json")
    sheet = os.path.join(glyphs_dir, "raw", "sheet-c-surface.webp")
    man = bg.load_manifest()
    alphas, corr = {}, {}
    for master, cell in MASTERS.items():
        im = bg.cell_image(sheet, cell, GRID)
        alphas[master] = bg.normalize(bg.key_alpha(im))
    corr["subway"] = man["glyphs"]["train-red"]["heading_correction_deg"]
    corr["commuter"] = man["glyphs"]["train-cr"]["heading_correction_deg"]
    written = []
    for slug, spec in sorted(colors.items()):
        master = spec.get("master", "subway")
        if master not in MASTERS:
            raise ValueError("line %r: master must be one of %s"
                             % (slug, sorted(MASTERS)))
        name = "train-%s" % slug
        if slug == "unknown" or not spec.get("color"):
            day_rgb, night_rgb = bg.DAY_BODY, bg.NIGHT_BODY
            subject = "train (%s silhouette, neutral, line unknown)" \
                % master
        else:
            day_rgb = hex_rgb(spec["color"])
            night_rgb = brighten(day_rgb)
            subject = "train (%s silhouette, %s tint)" \
                % (master, spec.get("label") or slug)
        alpha = alphas[master]
        bg.paint(alpha, day_rgb, bg.DAY_HALO).save(
            os.path.join(glyphs_dir, name + "-day.png"))
        bg.paint(alpha, night_rgb, bg.NIGHT_HALO).save(
            os.path.join(glyphs_dir, name + "-night.png"))
        man["glyphs"][name] = {
            "day": name + "-day.png",
            "night": name + "-night.png",
            "size_px": SIZE_PX,
            "heading_correction_deg": corr[master],
            "kind": "train",
            "subject": subject,
            "source": "raw/sheet-c-surface.webp cell %d,%d "
                      "via build_line_glyphs.py" % MASTERS[master],
        }
        man["categories"][name] = name
        written.append(name)
    bg.save_manifest(man)
    return written


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--colors", required=True,
                    help="JSON colour map: slug -> {color, master, label}")
    ap.add_argument("--glyphs-dir", default=GLYPHS_DIR)
    args = ap.parse_args(argv)
    with open(args.colors) as f:
        colors = json.load(f)
    written = build(colors, glyphs_dir=args.glyphs_dir)
    print("tinted: %s" % ", ".join(written))
    return 0


if __name__ == "__main__":
    sys.exit(main())
