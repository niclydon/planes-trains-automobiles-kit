"""The layered feed and geometry (display/layered_feed.py):
palette adaptation, line styles, flow, place names, geometry
shape, train rows and the feed document - all pure, no server.
"""
import os
import sys
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from common.config import load_config  # noqa: E402
from common.geo import Projector  # noqa: E402
from common.surface import Surface  # noqa: E402
from display import layered_feed  # noqa: E402
from render import basemap as basemap_mod  # noqa: E402
from render.themes import themed_palette  # noqa: E402

REPO = os.path.join(os.path.dirname(__file__), "..")


def _cfg():
    return load_config(os.path.join(REPO, "config.example.yaml"))


def _surface():
    return Surface({"name": "test", "width_px": 1920,
                    "height_px": 1080, "role": "primary-map"})


def _projector(cfg, surface):
    # The meta build_basemap would write, computed without
    # fetching tiles: frame spec + the projection origin math.
    from common import geo as _geo
    from common.config import home_latlon
    lat, lon, anchor_px, mpp = basemap_mod._frame_spec(cfg, surface,
                                                       "sky")
    zoom = _geo.zoom_for_mpp(lat, mpp)
    ax, ay = _geo.global_px(lat, lon, zoom)
    meta = {"zoom": zoom, "origin_x": ax - anchor_px[0],
            "origin_y": ay - anchor_px[1],
            "width": surface.width, "height": surface.height}
    return Projector(meta), meta


class TestPaletteAndStyles(unittest.TestCase):
    def test_page_palette_maps_kit_keys(self):
        pal = layered_feed.page_palette(
            themed_palette(_surface(), "night"))
        for key in ("CHIP_BG", "CHIP_TX", "COL_ARR", "COL_DEP",
                    "COL_RAIL", "HOME_DOT_COL"):
            self.assertIn(key, pal)
            self.assertEqual(len(pal[key]), 3)

    def test_train_style_by_route_and_label(self):
        cfg = _cfg()
        glyph, color, label = layered_feed.train_style(
            "100479", None, cfg)
        self.assertEqual(glyph, "train-1-line")
        self.assertEqual(color, [0, 132, 61])
        self.assertEqual(label, "1 Line")
        glyph, color, label = layered_feed.train_style(
            "999", "Mystery Line", cfg)
        self.assertEqual(glyph, "train")
        self.assertIsNone(color)
        self.assertEqual(label, "Mystery Line")


class TestAircraftRows(unittest.TestCase):
    def setUp(self):
        self.cfg = _cfg()
        self.cfg["airports"]["home_airport"] = "KSEA"

    def _ac(self, **kw):
        base = {"hex": "abc123", "callsign": "TEST1",
                "type_code": "B738", "description": "Boeing 737-800",
                "lat": 47.5, "lon": -122.3, "heading_deg": 90.0,
                "ground_speed_kt": 250.0, "fix_time": time.time(),
                "altitude_ft": 5000, "dist_km": 12.0,
                "route": {"origin": {"icao": "KBOS", "iata": "BOS"},
                          "dest": {"icao": "KSEA", "iata": "SEA"}}}
        base.update(kw)
        return base

    def test_flow_and_place_names(self):
        row = layered_feed.aircraft_row(self._ac(), self.cfg)
        # example home airport is KSEA: this flight arrives there
        self.assertEqual(row["flow"], "arr")
        self.assertEqual(row["dest_name"], "Seattle")
        self.assertEqual(row["origin_name"], "Boston")
        self.assertTrue(row["glyph_cat"])

    def test_unknown_airport_stays_a_code(self):
        row = layered_feed.aircraft_row(self._ac(route={
            "origin": {"icao": "ZZZZ", "iata": "ZZZ"},
            "dest": None}), self.cfg)
        self.assertEqual(row["origin"], "ZZZ")
        self.assertIn(row["origin_name"], (None, "ZZZ"))


class TestGeometry(unittest.TestCase):
    def test_geometry_shape(self):
        cfg = _cfg()
        surface = _surface()
        projector, _meta = _projector(cfg, surface)
        rail = {"routes": {"100479": {"polylines": [
            [[47.60, -122.33], [47.62, -122.31]]]}},
            "stations": [{"lat": 47.60, "lon": -122.33}]}
        geom = layered_feed.build_geometry(cfg, surface, projector,
                                           rail)
        self.assertEqual(geom["width"], 1920)
        self.assertEqual(len(geom["rings"]), 3)
        self.assertEqual(len(geom["radials"]), 2)
        self.assertEqual(len(geom["arc"]), 61)
        self.assertIn("100479", geom["rail"]["lines"])
        self.assertEqual(geom["rail"]["line_styles"]["100479"],
                         {"line": "1 Line", "color": [0, 132, 61]})
        self.assertEqual(len(geom["rail"]["stations"]), 1)
        self.assertGreater(geom["snap_px"], 0)
        self.assertEqual(geom["panel_reserve"][0], 18)
        self.assertEqual(geom["title"]["tz"], "UTC")  # example value

    def test_finals_from_config(self):
        cfg = _cfg()
        cfg.setdefault("airports", {})["finals"] = [
            {"threshold": [47.45, -122.31], "bearing_deg": 160,
             "label": "16R"}]
        surface = _surface()
        projector, _meta = _projector(cfg, surface)
        geom = layered_feed.build_geometry(cfg, surface, projector, {})
        self.assertEqual(len(geom["finals"]), 1)
        self.assertEqual(geom["finals"][0]["label"], "16R")
        self.assertEqual(len(geom["finals"][0]["pts"]), 2)


class TestFeed(unittest.TestCase):
    def test_feed_document(self):
        cfg = _cfg()
        surface = _surface()
        projector, _meta = _projector(cfg, surface)
        now = time.time()
        state = {"generated_at": now, "stale": False,
                 "aircraft": [{"hex": "abc123", "callsign": "TEST1",
                               "type_code": "B738", "lat": 47.5,
                               "lon": -122.3, "fix_time": now,
                               "route": {"origin": {"icao": "KBOS"},
                                         "dest": {"icao": "KSEA"}}}],
                 "context": {"weather": {"station": "KSEA",
                                         "wind": "18008KT",
                                         "flight_category": "VFR"},
                             "runway_config": {"label": "S FLOW"}}}
        vehicles = [{"id": "v1", "route": "100479", "label": "1 Line",
                     "lat": 47.60, "lon": -122.33, "t": now,
                     "bearing": 180.0}]
        rail = {"routes": {"100479": {"polylines": [
            [[47.59, -122.34], [47.61, -122.32]]]}},
            "stations": []}
        board = {"stops": [{"label": "King Street",
                            "departures": [
                                {"route": "100479",
                                 "headsign": "Angle Lake",
                                 "minutes_from_now": 4.0}]}]}
        palette = layered_feed.page_palette(
            themed_palette(surface, "night"))
        feed = layered_feed.build_feed(
            cfg, surface, state, vehicles, board, rail, projector,
            "night", "test", palette, "/basemap-night.png",
            layered_feed.OSM_CREDIT, None)
        self.assertEqual(feed["counts"]["aircraft"], 1)
        self.assertEqual(feed["counts"]["trains"], 1)
        self.assertEqual(feed["trains"][0]["line_color"], [0, 132, 61])
        self.assertEqual(feed["trains"][0]["glyph_cat"], "train-1-line")
        self.assertEqual(len(feed["trains"][0]["polyline"]), 2)
        self.assertEqual(feed["next_train"]["minutes"], 4.0)
        self.assertEqual(feed["next_train"]["line_label"], "1 Line")
        self.assertIn("KSEA", feed["ticker"])
        labels = [e["label"] for e in feed["legend"]]
        self.assertIn("1 LINE", labels)

    def test_regulars_panel_shapes(self):
        summary = {
            "passes_today": 5,
            "repeat_visitors": [{
                "registration": "N123AB", "callsign": "ABC123",
                "key": "abc", "type_desc": "CESSNA 172 SKYHAWK",
                "passes": 3, "closest_km": 2.34}],
            "closest": [{
                "registration": "N999ZZ", "callsign": None,
                "key": "def", "min_dist_km": 0.87,
                "end_epoch": 1797700000.0}],
        }
        panel = layered_feed.regulars_panel(summary,
                                            "America/New_York")
        self.assertEqual(panel["kind"], "regulars")
        self.assertEqual(panel["title"],
                         "PASS LEDGER \u00b7 TODAY")
        self.assertEqual(
            panel["lines"],
            ["N123AB \u00b7 Cessna 172 Skyhawk \u00b7 3 PASSES"
             " \u00b7 BEST 2.3 KM"])
        self.assertTrue(panel["stat_lines"][0].startswith(
            "CLOSEST TODAY \u00b7 N999ZZ \u00b7 0.9 KM \u00b7 "))
        self.assertIsNone(layered_feed.regulars_panel(None))
        self.assertIsNone(layered_feed.regulars_panel(
            {"passes_today": 0, "repeat_visitors": [],
             "closest": []}))

    def test_panel_fallback_rotation_and_single_source(self):
        regulars = {"kind": "regulars",
                    "title": "PASS LEDGER \u00b7 TODAY",
                    "lines": ["N123AB \u00b7 3 PASSES"],
                    "stat_lines": []}
        both = layered_feed.format_panel(
            None, ["CTX LINE"], "BOS", regulars=regulars)
        self.assertIn(both["kind"], ("context", "regulars"))
        self.assertEqual(
            layered_feed.format_panel(None, ["CTX LINE"], "BOS")
            ["kind"], "context")
        self.assertEqual(
            layered_feed.format_panel(None, None, "BOS",
                                      regulars=regulars)["kind"],
            "regulars")
        self.assertIsNone(layered_feed.format_panel(
            None, None, "BOS"))

    def test_feed_carries_the_ledger_field(self):
        cfg = _cfg()
        surface = _surface()
        projector, _meta = _projector(cfg, surface)
        palette = layered_feed.page_palette(
            themed_palette(surface, "night"))
        feed = layered_feed.build_feed(
            cfg, surface, {"generated_at": time.time()}, [], {},
            {}, projector, "night", "test", palette,
            "/basemap-night.png", layered_feed.OSM_CREDIT, None,
            ledger={"passes_today": 2})
        self.assertEqual(feed["ledger"], {"passes_today": 2})
        feed = layered_feed.build_feed(
            cfg, surface, {"generated_at": time.time()}, [], {},
            {}, projector, "night", "test", palette,
            "/basemap-night.png", layered_feed.OSM_CREDIT, None)
        self.assertIsNone(feed["ledger"])

    def test_stale_state_empties_the_sky(self):
        cfg = _cfg()
        surface = _surface()
        projector, _meta = _projector(cfg, surface)
        state = {"generated_at": time.time() - 10000, "stale": False,
                 "aircraft": [{"hex": "abc123", "lat": 47.5,
                               "lon": -122.3}]}
        palette = layered_feed.page_palette(
            themed_palette(surface, "night"))
        feed = layered_feed.build_feed(
            cfg, surface, state, [], {}, {}, projector, "night",
            "test", palette, "/basemap-night.png",
            layered_feed.OSM_CREDIT, None)
        self.assertEqual(feed["aircraft"], [])


if __name__ == "__main__":
    unittest.main()
