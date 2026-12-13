"""Sector filter + alert-rule tests.

The sector and alert logic lives in flights/sector.py; these
tests pin the behaviour the guide promises: the sector is a hard
filter, alerts fire once per aircraft entry, and the below-X-ft
rule is exactly what the user configured (including its known
side effect of catching ordinary airport traffic).
"""
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from flights.sector import AlertTracker, in_sector


HOME = (47.579, -122.311)
SECTOR = {"bearing_deg": [130, 250], "max_distance_km": 25,
          "max_altitude_ft": 8000}


def ac(lat, lon, alt, **kw):
    d = {"lat": lat, "lon": lon, "altitude_ft": alt,
         "hex": kw.pop("hex", "abc123"), "callsign": "ASA1"}
    d.update(kw)
    return d


def test_inside_sector():
    # Due south of home, 5 km, 4,000 ft: inside 130-250.
    from common.geo import destination_point
    lat, lon = destination_point(HOME[0], HOME[1], 180, 5)
    assert in_sector(ac(lat, lon, 4000), HOME, SECTOR)


def test_outside_bearing():
    from common.geo import destination_point
    lat, lon = destination_point(HOME[0], HOME[1], 0, 5)  # north
    assert not in_sector(ac(lat, lon, 4000), HOME, SECTOR)


def test_outside_altitude_and_distance():
    from common.geo import destination_point
    lat, lon = destination_point(HOME[0], HOME[1], 180, 5)
    assert not in_sector(ac(lat, lon, 9000), HOME, SECTOR)
    lat2, lon2 = destination_point(HOME[0], HOME[1], 180, 40)
    assert not in_sector(ac(lat2, lon2, 4000), HOME, SECTOR)


def test_alert_fires_once_per_entry():
    rules = {"widebody": True, "within_km": None, "below_ft": 2500,
             "helicopters": True}
    t = AlertTracker(rules)
    a = ac(47.5, -122.3, 2000, type_code="A359", is_widebody=True)
    first = t.check("abc123", a, 5.0, now=1000.0)
    assert first and "widebody" in first
    # Still inside: no re-fire.
    assert t.check("abc123", a, 5.0, now=1060.0) is None
    # Leaves, comes back: fires again.
    t.forget("abc123")
    assert t.check("abc123", a, 5.0, now=1120.0) is not None


def test_alert_below_rule_is_literal():
    rules = {"widebody": False, "within_km": None, "below_ft": 2500,
             "helicopters": False}
    t = AlertTracker(rules)
    a = ac(47.5, -122.3, 2400, type_code="B738")
    assert t.check("h1", a, 10.0, now=0.0) == ["below 2500 ft"]
    b = ac(47.5, -122.3, 2600, type_code="B738")
    assert t.check("h2", b, 10.0, now=0.0) is None


def test_alert_helicopter_and_within():
    rules = {"widebody": False, "within_km": 2.0, "below_ft": None,
             "helicopters": True}
    t = AlertTracker(rules)
    heli = ac(47.57, -122.31, 1200, type_code="EC35",
              category="helicopter")
    reasons = t.check("h9", heli, 1.5, now=0.0)
    assert "helicopter" in reasons and "within 2 km" in reasons
