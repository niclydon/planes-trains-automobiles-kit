"""Route-resolution tests for flights/opensky.py.

Everything runs against a fake transport: no network, no real
OpenSky account. The behaviours pinned here are the honesty
contract from the guide: tail numbers are never resolved,
cached routes cost no network, estimated routes must pass the
25 km acceptance gate, failures are cached briefly, and the
credit-costing step stops at the reserve floor.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from common.geo import destination_point
from flights import opensky
from flights.opensky import RouteResolver, is_probable_tail

NOW = 1_700_000_000.0
CFG = {"feeds": {"opensky": {"mode": "anonymous",
                             "min_credits_reserve": 40}}}

# A point in the middle of nowhere in particular; airports near
# and far from it are computed relative to it in the tests.
AC_LAT, AC_LON = 47.0, -122.0


class FakeTransport:
    """Callable transport with canned routes/flights responses
    and a call log. Signature accepts the optional body argument
    the built-in transport takes."""

    def __init__(self, routes_obj=None, routes_status=200,
                 flights_obj=None, flights_status=200,
                 credits=None):
        self.routes_obj = routes_obj
        self.routes_status = routes_status
        self.flights_obj = flights_obj
        self.flights_status = flights_status
        self.credits = credits
        self.calls = []

    def __call__(self, method, url, headers, body=None):
        self.calls.append(url)
        resp_headers = {}
        if self.credits is not None:
            resp_headers["X-Rate-Limit-Remaining"] = str(self.credits)
        if "/routes" in url:
            return self.routes_status, resp_headers, self.routes_obj
        if "/flights/aircraft" in url:
            return self.flights_status, resp_headers, self.flights_obj
        return 404, resp_headers, None

    def count(self, fragment):
        return sum(1 for u in self.calls if fragment in u)


def flight_record(dep_code, arr_code, callsign="ASA999",
                  last_seen=None, dep_dist_m=None, arr_dist_m=None):
    rec = {"icao24": "abc123", "callsign": callsign,
           "firstSeen": int(NOW - 3600),
           "lastSeen": int(last_seen or NOW - 600),
           "estDepartureAirport": dep_code,
           "estArrivalAirport": arr_code}
    if dep_dist_m is not None:
        rec["estDepartureAirportHorizDistance"] = dep_dist_m
    if arr_dist_m is not None:
        rec["estArrivalAirportHorizDistance"] = arr_dist_m
    return rec


# --- tail numbers -------------------------------------------------

def test_tail_numbers_detected():
    for cs in ("N12345", "N842JS", "N1", "C-FABC", "CFABC",
               "G-ABCD", "D-ABCD", "F-ABCD", "JA123A", "JA01KJ",
               "VH-ABC", "VHABC"):
        assert is_probable_tail(cs), cs


def test_airline_callsigns_are_not_tails():
    for cs in ("ASA123", "DLH2AB", "BAW117", "UAL1234", "FDX90",
               "VIR3W", "SWA2024", "JAL123"):
        assert not is_probable_tail(cs), cs


def test_tail_number_is_never_resolved(tmp_path):
    transport = FakeTransport(
        routes_obj={"callsign": "N12345", "route": ["KSEA", "KPDX"]})
    resolver = RouteResolver(str(tmp_path), transport=transport)
    route = resolver.resolve("N12345", "abc123", AC_LAT, AC_LON,
                             CFG, now=NOW)
    assert route == {"origin": None, "dest": None}
    assert transport.calls == []   # no network at all


# --- callsign cache -------------------------------------------------

def test_callsign_cache_hit_avoids_network(tmp_path):
    transport = FakeTransport(
        routes_obj={"callsign": "ASA999", "route": ["KSEA", "KPDX"]})
    resolver = RouteResolver(str(tmp_path), transport=transport)
    first = resolver.resolve("ASA999", "abc123", AC_LAT, AC_LON,
                             CFG, now=NOW)
    assert first["origin"]["icao"] == "KSEA"
    assert first["origin"]["iata"] == "SEA"
    assert first["dest"]["icao"] == "KPDX"
    calls_after_first = len(transport.calls)
    assert calls_after_first > 0
    # Second resolve, even days later within the TTL and with a
    # different airframe, comes from the cache file.
    second = resolver.resolve("ASA999", "def456", AC_LAT, AC_LON,
                              CFG, now=NOW + 3 * 24 * 3600)
    assert second == first
    assert len(transport.calls) == calls_after_first


def test_callsign_cache_expires_after_seven_days(tmp_path):
    transport = FakeTransport(
        routes_obj={"callsign": "ASA999", "route": ["KSEA", "KPDX"]})
    resolver = RouteResolver(str(tmp_path), transport=transport)
    resolver.resolve("ASA999", "abc123", AC_LAT, AC_LON, CFG, now=NOW)
    calls = len(transport.calls)
    resolver.resolve("ASA999", "abc123", AC_LAT, AC_LON, CFG,
                     now=NOW + 8 * 24 * 3600)
    assert len(transport.calls) > calls


# --- the acceptance gate --------------------------------------------

def _near_far_codes():
    """Two airport codes: one whose airport sits ~10 km from the
    aircraft, one ~100 km away. Uses KSEA (in the table) placed
    relative to the aircraft by construction: instead of moving
    the airport, move the aircraft."""
    return "KSEA"


def test_estimate_gate_accepts_near_airport(tmp_path):
    # Aircraft 10 km due north of KSEA (47.4502, -122.3088).
    lat, lon = destination_point(47.4502, -122.3088, 0, 10.0)
    rec = flight_record("KSEA", "KPDX")
    transport = FakeTransport(routes_obj=None, routes_status=404,
                              flights_obj=[rec])
    resolver = RouteResolver(str(tmp_path), transport=transport)
    route = resolver.resolve("ASA999", "abc123", lat, lon, CFG, now=NOW)
    assert route["origin"]["icao"] == "KSEA"
    assert route["dest"]["icao"] == "KPDX"


def test_estimate_gate_rejects_far_airport(tmp_path):
    # Aircraft 100 km due north of KSEA; the record claims the
    # flight departed KSEA and arrives KPDX, neither within 25 km.
    lat, lon = destination_point(47.4502, -122.3088, 0, 100.0)
    rec = flight_record("KSEA", "KPDX")
    transport = FakeTransport(routes_obj=None, routes_status=404,
                              flights_obj=[rec])
    resolver = RouteResolver(str(tmp_path), transport=transport)
    route = resolver.resolve("ASA999", "abc123", lat, lon, CFG, now=NOW)
    assert route == {"origin": None, "dest": None}


def test_gate_uses_feed_distance_for_unknown_airport(tmp_path):
    # Airport code not in the built-in table, but the feed's own
    # reported distance to the estimate is inside the gate.
    rec = flight_record("XXXX", "KPDX", dep_dist_m=5000)
    transport = FakeTransport(routes_obj=None, routes_status=404,
                              flights_obj=[rec])
    resolver = RouteResolver(str(tmp_path), transport=transport)
    route = resolver.resolve("ASA999", "abc123", AC_LAT, AC_LON,
                             CFG, now=NOW)
    assert route["origin"]["icao"] == "XXXX"
    assert route["origin"]["name"] is None   # never invented


def test_different_callsign_record_is_skipped(tmp_path):
    lat, lon = destination_point(47.4502, -122.3088, 0, 10.0)
    other = flight_record("KSEA", "KPDX", callsign="UAL555",
                          last_seen=NOW - 300)
    ours = flight_record("KSEA", "KSFO", callsign="ASA999",
                         last_seen=NOW - 900)
    transport = FakeTransport(routes_obj=None, routes_status=404,
                              flights_obj=[other, ours])
    resolver = RouteResolver(str(tmp_path), transport=transport)
    route = resolver.resolve("ASA999", "abc123", lat, lon, CFG, now=NOW)
    assert route["dest"]["icao"] == "KSFO"


# --- null caching ------------------------------------------------------

def test_null_result_is_cached_briefly(tmp_path):
    transport = FakeTransport(routes_obj=None, routes_status=404,
                              flights_obj=[])
    resolver = RouteResolver(str(tmp_path), transport=transport)
    route = resolver.resolve("ASA999", "abc123", AC_LAT, AC_LON,
                             CFG, now=NOW)
    assert route == {"origin": None, "dest": None}
    calls = len(transport.calls)
    assert calls > 0
    # Within 10 minutes: no new questions.
    resolver.resolve("ASA999", "abc123", AC_LAT, AC_LON, CFG,
                     now=NOW + 300)
    assert len(transport.calls) == calls
    # After 10 minutes the null cache has expired, but there is
    # still nothing new to ask: the /routes endpoint answered
    # 404 (OpenSky removed it; the resolver latches it off) and
    # the empty hex-flight result is inside its 45-minute cache.
    resolver.resolve("ASA999", "abc123", AC_LAT, AC_LON, CFG,
                     now=NOW + 11 * 60)
    assert len(transport.calls) == calls
    # After the 45-minute hex cache expires, the flights step
    # asks again: a null result is never trusted forever.
    resolver.resolve("ASA999", "abc123", AC_LAT, AC_LON, CFG,
                     now=NOW + 46 * 60)
    assert len(transport.calls) > calls


def test_hex_flight_cache_avoids_refetch(tmp_path):
    lat, lon = destination_point(47.4502, -122.3088, 0, 10.0)
    rec = flight_record("KSEA", "KPDX")
    transport = FakeTransport(routes_obj=None, routes_status=404,
                              flights_obj=[rec])
    resolver = RouteResolver(str(tmp_path), transport=transport)
    resolver.resolve("ASA999", "abc123", lat, lon, CFG, now=NOW)
    fetches = transport.count("/flights/aircraft")
    assert fetches == 1
    # A different callsign on the same airframe within 45 minutes
    # reuses the cached flight records.
    resolver.resolve("ASA111", "abc123", lat, lon, CFG, now=NOW + 600)
    assert transport.count("/flights/aircraft") == 1


# --- credit floor -------------------------------------------------------

def test_credit_floor_blocks_flights_step(tmp_path):
    # The routes call reports a balance under the reserve floor;
    # the credit-costing flights/aircraft step must not run, even
    # though it would have produced a gate-passing route.
    lat, lon = destination_point(47.4502, -122.3088, 0, 10.0)
    rec = flight_record("KSEA", "KPDX")
    transport = FakeTransport(routes_obj=None, routes_status=404,
                              flights_obj=[rec], credits=10)
    resolver = RouteResolver(str(tmp_path), transport=transport)
    route = resolver.resolve("ASA999", "abc123", lat, lon, CFG, now=NOW)
    assert route == {"origin": None, "dest": None}
    assert transport.count("/flights/aircraft") == 0
    assert resolver.credits_remaining == 10


def test_credits_above_floor_allow_flights_step(tmp_path):
    lat, lon = destination_point(47.4502, -122.3088, 0, 10.0)
    rec = flight_record("KSEA", "KPDX")
    transport = FakeTransport(routes_obj=None, routes_status=404,
                              flights_obj=[rec], credits=500)
    resolver = RouteResolver(str(tmp_path), transport=transport)
    route = resolver.resolve("ASA999", "abc123", lat, lon, CFG, now=NOW)
    assert route["origin"]["icao"] == "KSEA"
    assert transport.count("/flights/aircraft") == 1


# --- routes endpoint shape ----------------------------------------------

def test_unknown_airport_code_kept_without_name(tmp_path):
    transport = FakeTransport(
        routes_obj={"callsign": "ASA999", "route": ["KSEA", "ZZZZ"]})
    resolver = RouteResolver(str(tmp_path), transport=transport)
    route = resolver.resolve("ASA999", "abc123", AC_LAT, AC_LON,
                             CFG, now=NOW)
    assert route["dest"] == {"icao": "ZZZZ", "iata": None,
                             "name": None, "city": None}


def test_module_level_resolve_route(tmp_path):
    transport = FakeTransport(
        routes_obj={"callsign": "BAW117", "route": ["EGLL", "KJFK"]})
    route = opensky.resolve_route("BAW117", "abc123", AC_LAT, AC_LON,
                                  CFG, str(tmp_path), now=NOW,
                                  transport=transport)
    assert route["origin"]["icao"] == "EGLL"
    assert route["dest"]["iata"] == "JFK"
