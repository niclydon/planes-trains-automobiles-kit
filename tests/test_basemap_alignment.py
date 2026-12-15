"""Basemap alignment: the baked image and the projection the
renderers share must agree about where a place is.

The failure this pins: a bake whose resampling displaces the
geography from the projection metadata, so every overlay drawn
from the metadata (rings, finals, rail lines, targets) sits
offset from the streets under it - in the reference deployment
by ~285 px east and ~73 px south, invisible until someone
checked a known landmark against its projected pixel. The bake
here stitches tiles, crops the exact window, and resizes; this
test bakes with a fake tile source carrying one marked pixel
at a known world position and asserts the mark lands where the
shared Projector puts that position.
"""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from PIL import Image  # noqa: E402

from common import geo  # noqa: E402
from common.config import home_latlon  # noqa: E402
from common.surface import Surface  # noqa: E402
from render import basemap as basemap_mod  # noqa: E402
from render.themes import grade_basemap  # noqa: E402

REPO = os.path.join(os.path.dirname(__file__), "..")


def _cfg(tmp):
    import yaml
    with open(os.path.join(REPO, "config.example.yaml")) as f:
        cfg = yaml.safe_load(f)
    cfg["paths"] = {"data_dir": tmp}
    cfg["home"] = {"lat": 47.6062, "lon": -122.3321,
                   "label": "HOME", "timezone": "UTC"}
    return cfg


class TestAlignment(unittest.TestCase):
    def test_marked_pixel_lands_on_its_projection(self):
        tmp = tempfile.mkdtemp(prefix="basemap-align-")
        cfg = _cfg(tmp)
        surface = Surface({"name": "align", "width_px": 512,
                           "height_px": 288, "role": "primary-map",
                           "frame": {"home_pixel": [256, 200],
                                     "metres_per_pixel": 60}})
        lat, lon, anchor_px, mpp = basemap_mod._frame_spec(
            cfg, surface, "sky")
        zoom = geo.zoom_for_mpp(lat, mpp)
        tile_zoom = max(0, min(basemap_mod.MAX_TILE_ZOOM,
                               int(round(zoom))))
        # A world position one tile right and down from home's
        # tile, at a known tile-local pixel.
        hx, hy = geo.global_px(lat, lon, tile_zoom)
        tx, ty = int(hx // 256), int(hy // 256)
        mark_tx, mark_ty, mark_lx, mark_ly = tx + 1, ty, 40, 90
        mark_latlon = geo.inv_latlon(mark_tx * 256 + mark_lx + 3,
                                     mark_ty * 256 + mark_ly + 3,
                                     tile_zoom)

        def fake_tile(z, x, y):
            im = Image.new("RGB", (256, 256), (30, 30, 30))
            if (x, y) == (mark_tx, mark_ty):
                # a small block: a single pixel would not survive
                # the bake's resample as an exact colour
                for yy in range(mark_ly, mark_ly + 6):
                    for xx in range(mark_lx, mark_lx + 6):
                        im.putpixel((xx, yy), (255, 0, 0))
            return im

        orig = basemap_mod._fetch_tile
        basemap_mod._fetch_tile = fake_tile
        try:
            png_path, meta = basemap_mod.build_basemap(
                cfg, surface, "sky", force=True)
        finally:
            basemap_mod._fetch_tile = orig
        proj = geo.Projector(meta)
        ex, ey = proj.project(*mark_latlon)
        img = Image.open(png_path).convert("RGB")
        # search a small neighbourhood for the red mark
        found = None
        for yy in range(max(0, int(ey) - 4), min(288, int(ey) + 5)):
            for xx in range(max(0, int(ex) - 4), min(512, int(ex) + 5)):
                r, g, b = img.getpixel((xx, yy))
                if r > 200 and g < 80 and b < 80:
                    found = (xx, yy)
        self.assertIsNotNone(
            found,
            "mark projected to (%.1f, %.1f) not found in the bake "
            "nearby - bake and projection disagree" % (ex, ey))

    def test_home_projects_to_the_anchor_pixel(self):
        tmp = tempfile.mkdtemp(prefix="basemap-anchor-")
        cfg = _cfg(tmp)
        surface = Surface({"name": "anchor", "width_px": 512,
                           "height_px": 288, "role": "primary-map",
                           "frame": {"home_pixel": [256, 200],
                                     "metres_per_pixel": 60}})
        lat, lon, anchor_px, mpp = basemap_mod._frame_spec(
            cfg, surface, "sky")
        zoom = geo.zoom_for_mpp(lat, mpp)
        ax, ay = geo.global_px(lat, lon, zoom)
        meta = {"zoom": zoom, "origin_x": ax - anchor_px[0],
                "origin_y": ay - anchor_px[1],
                "width": surface.width, "height": surface.height}
        px, py = geo.Projector(meta).project(*home_latlon(cfg))
        self.assertAlmostEqual(px, anchor_px[0], delta=1.0)
        self.assertAlmostEqual(py, anchor_px[1], delta=1.0)

    def test_grade_preserves_size(self):
        img = Image.new("RGB", (64, 48), (120, 130, 140))
        for name in ("day", "night"):
            out = grade_basemap(img, name)
            self.assertEqual(out.size, (64, 48))


if __name__ == "__main__":
    unittest.main()
