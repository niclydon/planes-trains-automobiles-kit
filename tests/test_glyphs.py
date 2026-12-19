"""The glyph library: manifest integrity, tint correctness, and
the generalized line-tint builder (render/build_line_glyphs.py).
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

GLYPHS_DIR = os.path.join(os.path.dirname(__file__), "..", "src",
                          "render", "glyphs")
SRC = os.path.join(os.path.dirname(__file__), "..", "src")


def _manifest():
    with open(os.path.join(GLYPHS_DIR, "glyphs.json")) as f:
        return json.load(f)


class TestSizes(unittest.TestCase):
    def test_train_and_vessel_sizes_match_the_reference(self):
        # The reference deployment halved the surface glyphs
        # against the trains (estate item (z)): trains 46 -> 32,
        # the ship 48 -> 24, the motorboat 38 -> 19; the
        # sailboat was deliberately left the largest boat at 40.
        man = _manifest()
        for name, g in man["glyphs"].items():
            if g["kind"] == "train":
                self.assertEqual(g["size_px"], 32, name)
        self.assertEqual(man["glyphs"]["vessel"]["size_px"], 24)
        self.assertEqual(man["glyphs"]["motorboat"]["size_px"], 19)
        self.assertEqual(man["glyphs"]["sailboat"]["size_px"], 40)


class TestManifest(unittest.TestCase):
    def test_every_glyph_has_both_variants_on_disk(self):
        man = _manifest()
        self.assertGreaterEqual(len(man["glyphs"]), 17)
        for name, g in man["glyphs"].items():
            for key in ("day", "night"):
                path = os.path.join(GLYPHS_DIR, g[key])
                self.assertTrue(os.path.exists(path),
                                "%s %s missing" % (name, key))
            self.assertGreater(g["size_px"], 0)
            self.assertIn("heading_correction_deg", g)

    def test_categories_and_fallbacks_resolve(self):
        man = _manifest()
        for cat, name in man["categories"].items():
            self.assertIn(name, man["glyphs"], cat)
        for kind, name in man["fallbacks"].items():
            self.assertIn(name, man["glyphs"], kind)

    def test_tinted_train_carries_its_line_colour(self):
        from PIL import Image
        man = _manifest()
        # The shipped worked example: the red line's day glyph
        # body is the published red, within print tolerance.
        path = os.path.join(GLYPHS_DIR, man["glyphs"]["train-red"]["day"])
        im = Image.open(path).convert("RGBA")
        # saturated pixels only: the halo is near-white and
        # would wash the mean out; the body is the colour.
        px = [p for p in im.getdata()
              if p[3] > 200 and max(p[:3]) - min(p[:3]) > 60]
        self.assertTrue(px)
        r = sum(p[0] for p in px) / len(px)
        g = sum(p[1] for p in px) / len(px)
        b = sum(p[2] for p in px) / len(px)
        self.assertGreater(r, 150)          # red dominant
        self.assertLess(g, 110)
        self.assertLess(b, 110)


class TestLineGlyphBuilder(unittest.TestCase):
    def test_hex_and_brighten(self):
        sys.path.insert(0, SRC)
        from render import build_line_glyphs as blg
        self.assertEqual(blg.hex_rgb("#DA291C"), (218, 41, 28))
        self.assertEqual(blg.hex_rgb("00843D"), (0, 132, 61))
        night = blg.brighten((0, 61, 165))
        self.assertTrue(all(n > o for n, o in
                            zip(night, (0, 61, 165))))
        with self.assertRaises(ValueError):
            blg.hex_rgb("#12345")

    def test_build_into_a_copy(self):
        tmp = tempfile.mkdtemp(prefix="glyphs-test-")
        try:
            copy = os.path.join(tmp, "glyphs")
            shutil.copytree(GLYPHS_DIR, copy)
            colors = os.path.join(tmp, "colors.json")
            with open(colors, "w") as f:
                json.dump({"test-line": {"color": "#123456",
                                         "master": "commuter",
                                         "label": "Test Line"},
                           "unknown": {"master": "subway"}}, f)
            env = dict(os.environ, PYTHONPATH=SRC)
            out = subprocess.run(
                [sys.executable, "-m", "render.build_line_glyphs",
                 "--colors", colors, "--glyphs-dir", copy],
                capture_output=True, text=True, env=env)
            self.assertEqual(out.returncode, 0, out.stderr)
            self.assertTrue(os.path.exists(
                os.path.join(copy, "train-test-line-day.png")))
            self.assertTrue(os.path.exists(
                os.path.join(copy, "train-unknown-night.png")))
            with open(os.path.join(copy, "glyphs.json")) as f:
                man = json.load(f)
            self.assertIn("train-test-line", man["glyphs"])
            self.assertEqual(man["categories"]["train-test-line"],
                             "train-test-line")
            # the real library is untouched by the copy build
            self.assertNotIn("train-test-line", _manifest()["glyphs"])
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
