#!/usr/bin/env python3
"""Smoke tests for the render package.

No network: basemaps are synthetic solid-colour images whose
projection metadata is built with the same Projector math the
basemap builder writes. The fixture location is the fictional
worked example from the guide (a neighbourhood in Seattle), and
every aircraft, route, and railway here is invented.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from PIL import Image  # noqa: E402

from common import geo  # noqa: E402
from common.surface import Surface  # noqa: E402
from render import matrix  # noqa: E402
from render.basemap import load_basemap  # noqa: E402
from render.board import render_board, render_board_message  # noqa: E402
from render.palette import map_color, palette  # noqa: E402
from render.sky_map import render_alert_card, render_sky  # noqa: E402
from render.train_map import render_rail  # noqa: E402

HOME = (47.579, -122.311)  # fictional example home (see guide)
GEN = 1700000000.0


def make_cfg():
    return {
        "home": {"lat": HOME[0], "lon": HOME[1], "label": "HOME",
                 "timezone": "America/Los_Angeles"},
        "view": {"sky": {"home_pixel": [512, 72], "metres_per_pixel": 61},
                 "rail": {"center": [47.60, -122.32],
                          "metres_per_pixel": 24}},
        "sector": {"bearing_deg": [90, 270], "max_distance_km": 30,
                   "max_altitude_ft": 10000, "fix_freshness_s": 90,
                   "dead_reckon_max_age_s": 120},
        "airports": {"home_airport": "KSEA",
                     "finals": [{"threshold": [47.45, -122.31],
                                 "bearing_deg": 340, "label": "16R"}]},
        "paths": {"data_dir": "data"},
    }


def make_surface(**overrides):
    raw = {"name": "main-panel", "width_px": 1024, "height_px": 600,
           "orientation": "landscape", "color": "full",
           "role": "primary-map", "min_type_px": 11,
           "layers": ["aircraft", "rail", "vessels", "finals", "rings"],
           "density": "full", "alerts": "map",
           "frame": {"home_pixel": [512, 72], "metres_per_pixel": 61}}
    raw.update(overrides)
    return Surface(raw)


def make_portrait():
    return Surface({"name": "desk-panel", "width_px": 480,
                    "height_px": 640, "orientation": "portrait",
                    "color": "full", "role": "companion",
                    "min_type_px": 11, "layers": ["aircraft", "rings"],
                    "density": "reduced", "alerts": "card",
                    "frame": {"metres_per_pixel": 95}})


def projector_for(surface, mpp):
    zoom = geo.zoom_for_mpp(HOME[0], mpp)
    ax, ay = geo.global_px(HOME[0], HOME[1], zoom)
    hp = surface.home_pixel(HOME)
    meta = {"zoom": zoom, "origin_x": ax - hp[0], "origin_y": ay - hp[1],
            "width": surface.width, "height": surface.height}
    return geo.Projector(meta)


def fake_basemap(surface):
    return Image.new("RGB", surface.size, (24, 32, 44))


def _ac(lat, lon, **kw):
    ac = {"hex": kw.pop("hex", "abc123"), "callsign": "ASA123",
          "lat": lat, "lon": lon, "altitude_ft": 3000,
          "heading_deg": 350, "ground_speed_kt": 140,
          "type_code": "A359", "is_widebody": True, "category": None,
          "route": None, "fix_time": GEN - 10}
    ac.update(kw)
    ac["dist_km"] = geo.haversine_km(HOME[0], HOME[1], lat, lon)
    ac["bearing_deg"] = geo.bearing_deg(HOME[0], HOME[1], lat, lon)
    return ac


def fake_state():
    arr_lat, arr_lon = geo.destination_point(HOME[0], HOME[1], 180, 8)
    dep_lat, dep_lon = geo.destination_point(HOME[0], HOME[1], 200, 14)
    stale_lat, stale_lon = geo.destination_point(HOME[0], HOME[1],
                                                 150, 20)
    arrival = _ac(arr_lat, arr_lon, callsign="ASA123",
                  route={"origin": {"icao": "KDEN", "iata": "DEN",
                                    "city": "Denver"},
                         "dest": {"icao": "KSEA", "iata": "SEA",
                                  "city": "Seattle"}})
    departure = _ac(dep_lat, dep_lon, callsign="DAL456", hex="def456",
                    type_code="B739", altitude_ft=6500,
                    route={"origin": {"icao": "KSEA", "iata": "SEA",
                                      "city": "Seattle"},
                           "dest": {"icao": "KJFK", "iata": "JFK",
                                    "city": "New York"}})
    stale = _ac(stale_lat, stale_lon, callsign="UAL789", hex="789abc",
                type_code="A320", altitude_ft=9000,
                fix_time=GEN - 600)  # far past the freshness window
    return {"generated_at": GEN, "home": {"lat": HOME[0], "lon": HOME[1]},
            "sector": {"bearing_deg": [90, 270], "max_distance_km": 30},
            "aircraft": [arrival, departure, stale],
            "alerts": [{"hex": "abc123", "callsign": "ASA123",
                        "reasons": ["widebody"], "at": GEN - 5,
                        "aircraft": arrival}],
            "feed_status": {"provider": "adsb.fi", "ok": True,
                            "error": None}}


def fake_geometry():
    line = [geo.destination_point(HOME[0], HOME[1], 180, d)
            for d in (12, 6, 0)]
    line += [geo.destination_point(HOME[0], HOME[1], 0, d)
             for d in (6, 12)]
    return {"routes": {"1": {"polylines": [[list(p) for p in line]]}},
            "stations": [{"id": "s1", "name": "Beacon Hill",
                          "lat": line[2][0], "lon": line[2][1]}]}


def fake_board():
    return [{"label": "Beacon Hill",
             "departures": [
                 {"route": "1 Line", "headsign": "Northgate",
                  "minutes": 3, "status": None, "realtime": True},
                 {"route": "1 Line", "headsign": "Angle Lake",
                  "minutes": 12, "status": None, "realtime": False},
                 {"route": "1 Line", "headsign": "Northgate",
                  "minutes": 0.5, "status": None, "realtime": True}]}]


# ---------------------------------------------------------------- tests --

def test_sky_landscape_exact_size():
    surface = make_surface()
    proj = projector_for(surface, 61)
    img = render_sky(fake_state(), make_cfg(), surface,
                     fake_basemap(surface), proj,
                     rail_geometry=fake_geometry())
    assert img.size == (1024, 600)
    assert img.mode == "RGB"


def test_sky_portrait_exact_size():
    surface = make_portrait()
    proj = projector_for(surface, 95)
    img = render_sky(fake_state(), make_cfg(), surface,
                     fake_basemap(surface), proj, rail_geometry={})
    assert img.size == (480, 640)


def test_sky_feed_down_still_renders():
    surface = make_surface()
    proj = projector_for(surface, 61)
    state = fake_state()
    state["feed_status"] = {"provider": "adsb.fi", "ok": False,
                            "error": "timeout"}
    img = render_sky(state, make_cfg(), surface, fake_basemap(surface),
                     proj, rail_geometry={})
    assert img.size == (1024, 600)


def test_alert_card_exact_size():
    surface = make_portrait()
    card = render_alert_card(fake_state()["alerts"][0], make_cfg(),
                             surface)
    assert card.size == (480, 640)


def test_rail_exact_size():
    surface = make_surface()
    proj = projector_for(surface, 61)
    geometry = fake_geometry()
    line = geometry["routes"]["1"]["polylines"][0]
    vehicle = {"id": "v1", "route": "1", "label": "4021",
               "lat": line[3][0], "lon": line[3][1],
               "prev_lat": line[1][0], "prev_lon": line[1][1],
               "t": GEN, "prev_t": GEN - 60}
    img = render_rail([vehicle], geometry, make_cfg(), surface,
                      fake_basemap(surface), proj, GEN - 30)
    assert img.size == (1024, 600)


def test_board_exact_size():
    surface = make_portrait()
    img = render_board(fake_board(), make_cfg(), surface)
    assert img.size == (480, 640)
    msg = render_board_message(surface, "FEED DOWN")
    assert msg.size == (480, 640)


def test_matrix_empty_sky():
    state = {"aircraft": [], "feed_status": {"ok": True}}
    assert matrix.flights_lines(state) == ["NO FLIGHTS", "SKY CLEAR"]


def test_matrix_feed_down():
    state = {"aircraft": [], "feed_status": {"ok": False}}
    assert matrix.flights_lines(state) == ["FEED DOWN"]


def test_matrix_nearest_first_two_lines():
    lines = matrix.flights_lines(fake_state(), max_rows=1)
    assert lines[0].startswith("ASA123 A359")
    assert "SEA" in lines[1] and "km" in lines[1]


def test_matrix_trains_lines():
    board = fake_board()
    for dep, did in zip(board[0]["departures"], (0, 1, 0)):
        dep["direction_id"] = did
    lines = matrix.trains_lines(board)
    assert len(lines) == 1
    assert lines[0].startswith("Beacon Hill:")
    assert "3m" in lines[0] and "12m" in lines[0]


def test_palette_modes():
    full = make_surface()
    assert map_color((10, 20, 30), full) == (10, 20, 30)
    mono = make_surface(name="m", color="mono")
    r, g, b = map_color((200, 40, 40), mono)
    assert r == g == b
    blue = make_surface(name="b", color="mono-blue")
    r, g, b = map_color((200, 200, 200), blue)
    assert b > g > r
    eink = make_surface(name="e", color="eink-grey")
    assert map_color((123, 45, 200), eink)[0] in (0, 85, 170, 255)
    assert palette(eink)["bg"] == (255, 255, 255)


def test_load_basemap_missing_raises(tmp_path):
    cfg = make_cfg()
    cfg["paths"] = {"data_dir": str(tmp_path)}
    try:
        load_basemap(cfg, make_surface(), "sky")
    except FileNotFoundError as e:
        assert "basemap" in str(e)
    else:
        raise AssertionError("expected FileNotFoundError")


# --- chip lines: route, else operator, else numbers -----------------

def test_chip_lines_route_first():
    from render.sky_map import _chip_lines
    ac = {"callsign": "ASA123", "type_code": "B739",
          "route": {"origin": {"icao": "KSEA", "iata": "SEA"},
                    "dest": {"icao": "KPDX", "iata": "PDX"}},
          "operator_display": "ALASKA", "operator_role": None,
          "altitude_ft": 3000, "dist_km": 4.2}
    lines = _chip_lines(ac, 3)
    assert lines[0] == "ASA123 B739"
    assert lines[1] == "SEA>PDX"
    assert "3,000 ft" in lines[2]


def test_chip_lines_operator_when_no_route():
    from render.sky_map import _chip_lines
    ac = {"callsign": "N54321", "type_code": "C172",
          "route": {"origin": None, "dest": None},
          "operator_display": "HARBOR AIR TOURS",
          "operator_role": "TOUR",
          "altitude_ft": 1500, "dist_km": 2.0}
    lines = _chip_lines(ac, 3)
    assert lines[1] == "HARBOR AIR TOURS (TOUR)"
    assert "1,500 ft" in lines[2]


def test_chip_lines_numbers_when_nothing_known():
    from render.sky_map import _chip_lines
    ac = {"callsign": "N99999", "type_code": "C172",
          "route": {"origin": None, "dest": None},
          "altitude_ft": 1500, "dist_km": 2.0}
    lines = _chip_lines(ac, 3)
    assert len(lines) == 2 and "1,500 ft" in lines[1]
