"""Info-panel and hi-res tests for render/panel.py and the
render/sky_map.py integration.

Pinned here: the panel draws at the surface's native size (the
hi-res rule - authored at the 1080-line reference, never an
upscaled smaller render), the spotlight and context-fallback
shapes, the too-small-surface refusal (the estate's 1024x600
panel deliberately never shipped one), scale-aware chip icon
tiles, and a full themed 1920x1080 sky frame with the panel
layer on.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from PIL import Image

from common import geo
from common.surface import Surface
from flights import blurbs
from render import panel as panel_mod
from render import themes
from render.sky_map import _icon_cap, render_sky

HOME = (47.579, -122.311)  # fictional example home (see guide)
GEN = 1700000000.0


def make_cfg():
    return {
        "home": {"lat": HOME[0], "lon": HOME[1], "label": "HOME",
                 "timezone": "America/Los_Angeles"},
        "view": {"sky": {"home_pixel": [960, 140],
                         "metres_per_pixel": 61}},
        "sector": {"bearing_deg": [90, 270], "max_distance_km": 30,
                   "max_altitude_ft": 10000, "fix_freshness_s": 90,
                   "dead_reckon_max_age_s": 120},
        "airports": {"home_airport": "KSEA", "finals": []},
        "display": {"type_icons": True, "logos_dir": None},
        "paths": {"data_dir": "data"},
    }


def big_surface(**overrides):
    raw = {"name": "big-screen", "width_px": 1920, "height_px": 1080,
           "orientation": "landscape", "color": "full",
           "role": "primary-map", "min_type_px": 11,
           "layers": ["aircraft", "rings", "info-panel"],
           "density": "full", "alerts": "map",
           "frame": {"home_pixel": [960, 140], "metres_per_pixel": 61}}
    raw.update(overrides)
    return Surface(raw)


def projector_for(surface, mpp=61):
    zoom = geo.zoom_for_mpp(HOME[0], mpp)
    ax, ay = geo.global_px(HOME[0], HOME[1], zoom)
    hp = surface.home_pixel(HOME)
    meta = {"zoom": zoom, "origin_x": ax - hp[0], "origin_y": ay - hp[1],
            "width": surface.width, "height": surface.height}
    return geo.Projector(meta)


def _entry():
    ac = {"hex": "a1b2c3", "callsign": "HBR204", "registration": "N204HT",
          "type_code": "C208", "type_desc": "Cessna 208B Grand Caravan",
          "route": {"origin": {"icao": "KSEA", "iata": "SEA"},
                    "dest": {"icao": "KFRD", "iata": "FRD"}},
          "altitude_ft": 2500, "dist_km": 6.4, "ground_speed_kt": 140,
          "heading_deg": 180, "operator_display": "HARBOR AIR TOURS",
          "operator_role": "TOUR", "is_helicopter": False,
          "cool_reasons": ["below 3000 ft"]}
    d = blurbs.build_dossier(ac)
    return {"dossier": d, "blurb": blurbs.compose_blurb(d),
            "stat_line": blurbs.stat_line(d)}


def test_panel_spotlight_draws_native_rect():
    s = big_surface()
    img = Image.new("RGB", s.size, (24, 32, 44))
    pal = themes.themed_palette(s, "night")
    rect = panel_mod.draw_info_panel(img, s, pal, _entry(), [],
                                     airport_label="SEA")
    assert rect is not None
    x, y, w, h = rect
    # native 1080-line reference: the panel is its authored size
    assert w == 620 and x == 1920 - 620 - 18 and y == 18
    assert 0 < h < 1080 // 2
    # the panel region is no longer the flat basemap colour
    region = img.crop((x + 30, y + 30, x + 90, y + 60))
    assert set(region.getdata()) != {(24, 32, 44)}


def test_panel_context_fallback():
    s = big_surface()
    img = Image.new("RGB", s.size, (24, 32, 44))
    pal = themes.themed_palette(s, "day")
    lines = blurbs.context_lines({
        "weather": {"station": "KSEA", "stale": False,
                    "metar": {"wind_dir_deg": 180, "wind_kt": 8,
                              "visibility_mi": 10, "cover": "CLR",
                              "flight_category": "VFR"}},
        "runway_config": {"flow": "south", "confidence": "high",
                          "arrival_runways": ["16R"],
                          "departure_runways": ["16C"]},
        "airport_status": {"summary": "no programs in effect"},
        "nws_alerts": []}, airport_label="SEA")
    assert lines
    rect = panel_mod.draw_info_panel(img, s, pal, None, lines,
                                     airport_label="SEA")
    assert rect is not None and rect[2] == 620


def test_panel_refuses_small_surfaces():
    small = Surface({"name": "portal", "width_px": 1024,
                     "height_px": 600, "orientation": "landscape",
                     "color": "full", "role": "primary-map",
                     "min_type_px": 11, "layers": ["aircraft"],
                     "density": "full", "alerts": "map"})
    assert panel_mod.panel_available(small) is False
    assert panel_mod.panel_reserve(small) is None
    img = Image.new("RGB", small.size, (24, 32, 44))
    pal = themes.themed_palette(small, "night")
    assert panel_mod.draw_info_panel(img, small, pal, _entry(), []) \
        is None
    # and nothing to show is nothing drawn, even on a big surface
    s = big_surface()
    img = Image.new("RGB", s.size, (24, 32, 44))
    pal = themes.themed_palette(s, "night")
    assert panel_mod.draw_info_panel(img, s, pal, None, []) is None


def test_icon_cap_scales_with_frame():
    assert _icon_cap(1.0) == 44     # the 600-line reference size
    assert _icon_cap(1.8) == 79     # native 1080-line frame
    assert _icon_cap(4.0) == 96     # capped under the 140 px source


def _state():
    return {
        "generated_at": GEN, "home": {"lat": HOME[0], "lon": HOME[1]},
        "feed_status": {"ok": True},
        "aircraft": [{
            "hex": "a1b2c3", "callsign": "HBR204", "type_code": "C208",
            "lat": 47.52, "lon": -122.30, "heading_deg": 180,
            "ground_speed_kt": 140, "altitude_ft": 2500,
            "dist_km": 6.4, "fix_time": GEN,
            "route": {"origin": {"icao": "KSEA", "iata": "SEA"},
                      "dest": {"icao": "KFRD", "iata": "FRD"}},
            "operator_display": "HARBOR AIR TOURS",
            "operator_role": "TOUR", "is_helicopter": False,
        }],
        "alerts": [{"hex": "a1b2c3", "reasons": ["below 3000 ft"],
                    "at": GEN}],
        "context": {
            "weather": {"station": "KSEA", "stale": False,
                        "metar": {"wind_dir_deg": 180, "wind_kt": 8,
                                  "visibility_mi": 10, "cover": "CLR",
                                  "flight_category": "VFR"}},
            "runway_config": {}, "airport_status": {},
            "nws_alerts": []},
    }


def test_render_sky_hires_themed_with_panel():
    s = big_surface()
    cfg = make_cfg()
    state = _state()
    payload = blurbs.build_payload(state, now=GEN)
    entry = blurbs.spotlight(payload, now=GEN)
    assert entry is not None
    panel = {"entry": entry,
             "context": blurbs.context_lines(state["context"],
                                             airport_label="SEA"),
             "airport_label": "SEA", "logos_dir": None}
    basemap = Image.new("RGB", s.size, (200, 210, 220))
    graded = themes.grade_basemap(basemap, "day")
    img = render_sky(state, cfg, s, graded, projector_for(s),
                     theme="day", panel=panel)
    # exactly the surface's native size, and not a flat image
    assert img.size == (1920, 1080)
    assert len(set(img.getdata())) > 50
    # the same frame without the layer/panel still renders
    plain = render_sky(state, cfg, s, basemap, projector_for(s))
    assert plain.size == (1920, 1080)
