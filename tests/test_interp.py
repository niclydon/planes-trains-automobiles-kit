import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from transit.interp import interpolate, point_at_distance, project_along

# A straight eastbound line at lat 40: 0.01 deg of longitude is
# about 853 m there.
STRAIGHT = [(40.0, -73.0), (40.0, -72.99)]

# An L: east along lat 40, then north. The corner is at
# (40.0, -72.99); the north leg is about 1105 m.
ELL = [(40.0, -73.0), (40.0, -72.99), (40.01, -72.99)]


def test_project_along_endpoints():
    assert project_along(STRAIGHT, 40.0, -73.0) == 0.0
    total = project_along(STRAIGHT, 40.0, -72.99)
    assert 840 < total < 870, total


def test_point_at_distance_clamps_to_ends():
    assert point_at_distance(STRAIGHT, -50) == (40.0, -73.0)
    lat, lon = point_at_distance(STRAIGHT, 10 ** 9)
    assert abs(lat - 40.0) < 1e-9 and abs(lon - -72.99) < 1e-9


def test_midpoint_time_gives_midpoint_along_line():
    fix_a = {"lat": 40.0, "lon": -73.0, "t": 1000.0}
    fix_b = {"lat": 40.0, "lon": -72.99, "t": 1100.0}
    lat, lon = interpolate(STRAIGHT, fix_a, fix_b, 1050.0)
    assert abs(lat - 40.0) < 1e-6
    assert abs(lon - -72.995) < 1e-4, lon


def test_after_newest_fix_clamps_never_extrapolates():
    fix_a = {"lat": 40.0, "lon": -73.0, "t": 1000.0}
    fix_b = {"lat": 40.0, "lon": -72.99, "t": 1100.0}
    lat, lon = interpolate(STRAIGHT, fix_a, fix_b, 999999.0)
    assert abs(lat - 40.0) < 1e-6 and abs(lon - -72.99) < 1e-6


def test_before_oldest_fix_clamps():
    fix_a = {"lat": 40.0, "lon": -73.0, "t": 1000.0}
    fix_b = {"lat": 40.0, "lon": -72.99, "t": 1100.0}
    lat, lon = interpolate(STRAIGHT, fix_a, fix_b, 0.0)
    assert abs(lat - 40.0) < 1e-6 and abs(lon - -73.0) < 1e-6


def test_same_projected_point_stays_put():
    # Both fixes project to (nearly) the same place on the line:
    # the marker sits there for the whole window.
    fix_a = {"lat": 40.0, "lon": -72.995, "t": 1000.0}
    fix_b = {"lat": 40.001, "lon": -72.995, "t": 1100.0}
    lat, lon = interpolate(STRAIGHT, fix_a, fix_b, 1050.0)
    assert abs(lon - -72.995) < 1e-4, lon


def test_bent_line_interpolates_around_the_corner():
    # Halfway in time between the two ends of the L is past the
    # corner (the east leg is shorter than the north leg), on
    # the north leg at lon -72.99. A straight-line interpolation
    # would cut the corner and land near lon -72.995.
    fix_a = {"lat": 40.0, "lon": -73.0, "t": 1000.0}
    fix_b = {"lat": 40.01, "lon": -72.99, "t": 1200.0}
    lat, lon = interpolate(ELL, fix_a, fix_b, 1100.0)
    assert abs(lon - -72.99) < 5e-4, lon
    assert 40.0005 < lat < 40.002, lat


def test_quarter_time_still_on_first_leg():
    fix_a = {"lat": 40.0, "lon": -73.0, "t": 1000.0}
    fix_b = {"lat": 40.01, "lon": -72.99, "t": 1200.0}
    lat, lon = interpolate(ELL, fix_a, fix_b, 1050.0)
    assert abs(lat - 40.0) < 1e-6
    assert -72.999 < lon < -72.99, lon
