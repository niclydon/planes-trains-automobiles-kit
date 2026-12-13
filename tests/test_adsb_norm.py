"""Normalization tests for flights/adsb.py.

Pins the normalized aircraft shape and the honesty rules: an
aircraft on the ground has altitude_ft None (never zero, never
estimated), and an entry without a position is dropped rather
than placed somewhere guessed.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from flights.adsb import (normalize_aircraft, normalize_payload,
                          provider_url)

SAMPLE_PAYLOAD = {
    "now": 1700000000.0,
    "messages": 12345,
    "aircraft": [
        {"hex": "A1B2C3", "type": "adsb_icao", "flight": "ASA999  ",
         "alt_baro": 3500, "alt_geom": 3600, "gs": 142.5,
         "track": 181.2, "lat": 47.44, "lon": -122.31,
         "seen_pos": 0.4, "r": "N12345", "t": "B738",
         "desc": "BOEING 737-800", "category": "A3"},
        {"hex": "def456", "type": "adsb_icao", "flight": "UAL555",
         "alt_baro": "ground", "gs": 0.0, "track": 90.0,
         "lat": 47.45, "lon": -122.30, "seen_pos": 1.2,
         "r": "N67890", "t": "A359", "desc": "AIRBUS A-350-900",
         "category": "A5"},
        {"hex": "789abc", "type": "mlat", "alt_baro": 5000,
         "seen": 3.0, "t": "C172"},
        # ^ no lat/lon: must be dropped, not placed.
    ],
}


def test_normalize_payload_shape():
    out = normalize_payload(SAMPLE_PAYLOAD)
    assert len(out) == 2
    first = out[0]
    assert first["hex"] == "a1b2c3"          # lowercased
    assert first["callsign"] == "ASA999"      # whitespace stripped
    assert first["lat"] == 47.44 and first["lon"] == -122.31
    assert first["altitude_ft"] == 3500       # barometric altitude
    assert first["heading_deg"] == 181.2
    assert first["ground_speed_kt"] == 142.5
    assert first["registration"] == "N12345"
    assert first["type_code"] == "B738"
    assert first["description"] == "BOEING 737-800"
    assert first["category"] == "A3"
    assert first["seen_s"] == 0.4


def test_ground_altitude_is_none_not_zero():
    out = normalize_payload(SAMPLE_PAYLOAD)
    ground = [a for a in out if a["hex"] == "def456"][0]
    assert ground["altitude_ft"] is None


def test_missing_altitude_is_none():
    ac = normalize_aircraft({"hex": "abc123", "lat": 1.0, "lon": 2.0})
    assert ac["altitude_ft"] is None
    assert ac["callsign"] is None
    assert ac["heading_deg"] is None
    assert ac["seen_s"] is None


def test_positionless_entry_dropped():
    assert normalize_aircraft({"hex": "abc123"}) is None
    assert normalize_aircraft({"lat": 1.0, "lon": 2.0}) is None
    assert normalize_aircraft("not a dict") is None


def test_seen_fallback_to_seen_field():
    ac = normalize_aircraft({"hex": "abc123", "lat": 1.0, "lon": 2.0,
                             "seen": 7.5})
    assert ac["seen_s"] == 7.5


def test_provider_urls():
    assert provider_url("adsb.fi", None, 47.0, -122.0, 20) == \
        "https://opendata.adsb.fi/api/0/lat/47.0/lon/-122.0/dist/20"
    assert provider_url("airplanes.live", None, 47.0, -122.0, 20) == \
        "https://api.airplanes.live/v2/point/47.0/-122.0/20"
    assert provider_url("adsb.lol", "https://api.adsb.lol/", 47.0,
                        -122.0, 20) == \
        "https://api.adsb.lol/v2/lat/47.0/lon/-122.0/dist/20"
    assert provider_url("local", "http://127.0.0.1:8080/data.json",
                        47.0, -122.0, 20) == \
        "http://127.0.0.1:8080/data.json"


def test_normalize_ac_key_payload():
    # adsb.lol / adsb.fi readsb-style shape: the list lives under
    # "ac", not "aircraft" (verified live, December 2026).
    from flights.adsb import normalize_payload
    payload = {"ac": [{"hex": "a6fe31", "flight": "N55MM   ",
                       "lat": 47.4, "lon": -122.3, "alt_baro": 925,
                       "track": 213.4, "gs": 101.8, "r": "N55MM",
                       "t": "S22T", "category": "A1", "seen_pos": 1.2}],
               "total": 1}
    out = normalize_payload(payload)
    assert len(out) == 1
    assert out[0]["callsign"] == "N55MM"
    assert out[0]["altitude_ft"] == 925
    assert out[0]["type_code"] == "S22T"
