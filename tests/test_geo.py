import math
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from common.geo import (bearing_deg, bearing_in_window, decode_polyline,
                        destination_point, global_px, haversine_km,
                        inv_latlon, point_to_polyline_dist_m, Projector)


def test_haversine_known():
    # One degree of latitude is about 111.19 km.
    d = haversine_km(40.0, -73.0, 41.0, -73.0)
    assert 111.0 < d < 111.4, d


def test_bearing_cardinals():
    assert abs(bearing_deg(40.0, -73.0, 41.0, -73.0) - 0.0) < 0.01
    assert abs(bearing_deg(40.0, -73.0, 40.0, -72.0) - 90.0) < 1.0
    assert abs(bearing_deg(40.0, -73.0, 39.0, -73.0) - 180.0) < 0.01


def test_destination_roundtrip():
    lat, lon = destination_point(40.0, -73.0, 90.0, 10.0)
    assert abs(haversine_km(40.0, -73.0, lat, lon) - 10.0) < 0.05
    assert abs(bearing_deg(40.0, -73.0, lat, lon) - 90.0) < 0.5


def test_bearing_window_wrap():
    assert bearing_in_window(355, [350, 20])
    assert bearing_in_window(10, [350, 20])
    assert not bearing_in_window(180, [350, 20])
    assert bearing_in_window(180, [90, 270])
    assert not bearing_in_window(0, [90, 270])
    assert bearing_in_window(0, [0, 360])


def test_mercator_roundtrip():
    x, y = global_px(47.5, -122.3, 11.5)
    lat, lon = inv_latlon(x, y, 11.5)
    assert abs(lat - 47.5) < 1e-6 and abs(lon - -122.3) < 1e-6


def test_projector_roundtrip():
    cx, cy = global_px(47.5, -122.3, 11.0)
    meta = {"zoom": 11.0, "origin_x": cx - 512, "origin_y": cy - 300,
            "width": 1024, "height": 600}
    p = Projector(meta)
    x, y = p.project(47.5, -122.3)
    assert abs(x - 512) < 0.01 and abs(y - 300) < 0.01
    lat, lon = p.unproject(x, y)
    assert abs(lat - 47.5) < 1e-6 and abs(lon - -122.3) < 1e-6


def test_polyline_decode_known():
    # The canonical example from the encoded-polyline spec.
    pts = decode_polyline("_p~iF~ps|U_ulLnnqC_mqNvxq`@")
    assert len(pts) == 3
    assert abs(pts[0][0] - 38.5) < 2e-5
    assert abs(pts[0][1] - -120.2) < 2e-5
    assert abs(pts[2][0] - 43.252) < 1e-3


def test_point_to_line():
    line = [(40.0, -73.0), (41.0, -73.0)]
    d = point_to_polyline_dist_m((40.5, -73.0), line)
    assert d < 50, d
    d2 = point_to_polyline_dist_m((40.5, -72.0), line)
    assert d2 > 50000, d2
