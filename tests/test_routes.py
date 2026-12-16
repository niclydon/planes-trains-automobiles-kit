"""Route-chain tests for flights/routes.py, fr24.py, adsbdb.py.

One fake transport serves all three network sources, so the
chain's ORDER is what is pinned: FR24's live leg beats the
schedule database, which beats the credit-costing OpenSky
lookup; a source that answers ends the chain; tail numbers are
never asked about; and the chain's caches make repeat questions
free.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from flights import adsbdb, fr24, routes

NOW = 1_700_000_000.0
HOME = (47.45, -122.30)          # over the fictional example city
AC_LAT, AC_LON = 47.45, -122.30
HEX = "abc123"

CFG = {"home": {"lat": HOME[0], "lon": HOME[1]},
       "feeds": {"fr24": {"enabled": True,
                          "token_env": "FR24_TEST_TOKEN"},
                 "adsbdb": {"enabled": True},
                 "opensky": {"mode": "anonymous",
                             "min_credits_reserve": 40}}}


class FakeTransport:
    """Dispatches by host/path; records (url, headers) in order."""

    def __init__(self, fr24_rows=None, adsbdb_route=None,
                 opensky_flights=None):
        self.fr24_rows = fr24_rows if fr24_rows is not None else []
        self.adsbdb_route = adsbdb_route
        self.opensky_flights = opensky_flights or []
        self.calls = []

    def __call__(self, method, url, headers, body=None):
        self.calls.append((url, headers))
        if "fr24api.flightradar24.com" in url:
            return 200, {}, {"data": self.fr24_rows}
        if "api.adsbdb.com" in url:
            if self.adsbdb_route is None:
                return 200, {}, {"response": {"flightroute": None}}
            o, d = self.adsbdb_route
            return 200, {}, {"response": {"flightroute": {
                "origin": {"icao_code": o},
                "destination": {"icao_code": d}}}}
        if "/routes" in url:
            return 404, {}, None          # endpoint removed upstream
        if "/flights/aircraft" in url:
            return 200, {}, self.opensky_flights
        return 404, {}, None

    def urls(self):
        return [u for u, _h in self.calls]

    def count(self, fragment):
        return sum(1 for u in self.urls() if fragment in u)


def _os_flight(dep, arr, callsign="ASA999"):
    return {"icao24": HEX, "callsign": callsign,
            "firstSeen": int(NOW - 3600), "lastSeen": int(NOW - 600),
            "estDepartureAirport": dep, "estArrivalAirport": arr}


def _chain(tmp_path, transport):
    return routes.RouteChain(str(tmp_path), transport=transport)


def test_fr24_wins_and_ends_the_chain(tmp_path, monkeypatch):
    monkeypatch.setenv("FR24_TEST_TOKEN", "test-token")
    t = FakeTransport(
        fr24_rows=[{"hex": HEX, "orig_icao": "KSEA",
                    "dest_icao": "KPDX"}],
        adsbdb_route=("KSEA", "KGEG"),
        opensky_flights=[_os_flight("KSEA", "KBOI")])
    route = _chain(tmp_path, t).resolve(
        "ASA999", HEX, AC_LAT, AC_LON, CFG, home=HOME, now=NOW)
    assert route["origin"]["icao"] == "KSEA"
    assert route["dest"]["icao"] == "KPDX"      # FR24's live leg
    assert t.count("adsbdb") == 0
    assert t.count("opensky-network") == 0


def test_fr24_sector_call_is_shared(tmp_path, monkeypatch):
    monkeypatch.setenv("FR24_TEST_TOKEN", "test-token")
    t = FakeTransport(fr24_rows=[
        {"hex": HEX, "orig_icao": "KSEA", "dest_icao": "KPDX"},
        {"hex": "def456", "orig_icao": "KPDX", "dest_icao": "KSEA"}])
    chain = _chain(tmp_path, t)
    chain.resolve("ASA999", HEX, AC_LAT, AC_LON, CFG, home=HOME,
                  now=NOW)
    r2 = chain.resolve("ASA111", "def456", AC_LAT, AC_LON, CFG,
                       home=HOME, now=NOW)
    assert r2["dest"]["icao"] == "KSEA"
    assert t.count("flight-positions") == 1     # one sector call


def test_fr24_request_shape(tmp_path, monkeypatch):
    monkeypatch.setenv("FR24_TEST_TOKEN", "test-token")
    t = FakeTransport()
    _chain(tmp_path, t).resolve("ASA999", HEX, AC_LAT, AC_LON, CFG,
                                home=HOME, now=NOW)
    url, headers = t.calls[0]
    assert url.startswith(
        "https://fr24api.flightradar24.com/api/live/"
        "flight-positions/full?bounds=")
    assert "/api/v1" not in url                  # the documented trap
    assert headers["Authorization"] == "Bearer test-token"
    assert "Mozilla" in headers["User-Agent"]    # browser UA mandatory


def test_adsbdb_second_when_fr24_disabled(tmp_path):
    cfg = {"feeds": {"fr24": {"enabled": False},
                     "adsbdb": {"enabled": True},
                     "opensky": {"mode": "anonymous",
                                 "min_credits_reserve": 40}}}
    t = FakeTransport(adsbdb_route=("KSEA", "KGEG"),
                      opensky_flights=[_os_flight("KSEA", "KBOI")])
    route = _chain(tmp_path, t).resolve(
        "ASA999", HEX, AC_LAT, AC_LON, cfg, home=HOME, now=NOW)
    assert route["dest"]["icao"] == "KGEG"       # the schedule answer
    assert t.count("flight-positions") == 0
    assert t.count("opensky-network") == 0


def test_opensky_last_and_order(tmp_path, monkeypatch):
    monkeypatch.setenv("FR24_TEST_TOKEN", "test-token")
    t = FakeTransport(fr24_rows=[], adsbdb_route=None,
                      opensky_flights=[_os_flight("KSEA", "KPDX")])
    route = _chain(tmp_path, t).resolve(
        "ASA999", HEX, AC_LAT, AC_LON, CFG, home=HOME, now=NOW)
    assert route["dest"]["icao"] == "KPDX"
    order = [next(k for k in ("fr24api", "adsbdb", "opensky-network")
                  if k in u) for u in t.urls()]
    assert order == ["fr24api", "adsbdb", "opensky-network",
                     "opensky-network"] or order[:3] == [
                         "fr24api", "adsbdb", "opensky-network"]


def test_tail_number_never_asked(tmp_path, monkeypatch):
    monkeypatch.setenv("FR24_TEST_TOKEN", "test-token")
    t = FakeTransport()
    route = _chain(tmp_path, t).resolve(
        "N12345", HEX, AC_LAT, AC_LON, CFG, home=HOME, now=NOW)
    assert route == {"origin": None, "dest": None, "source": None}
    assert t.calls == []


def test_chain_cache_makes_repeat_free(tmp_path, monkeypatch):
    monkeypatch.setenv("FR24_TEST_TOKEN", "test-token")
    t = FakeTransport(
        fr24_rows=[{"hex": HEX, "orig_icao": "KSEA",
                    "dest_icao": "KPDX"}])
    chain = _chain(tmp_path, t)
    chain.resolve("ASA999", HEX, AC_LAT, AC_LON, CFG, home=HOME,
                  now=NOW)
    calls = len(t.calls)
    again = chain.resolve("ASA999", HEX, AC_LAT, AC_LON, CFG,
                          home=HOME, now=NOW + 3600)
    assert again["dest"]["icao"] == "KPDX"
    assert len(t.calls) == calls


def test_all_sources_missing_is_unknown(tmp_path, monkeypatch):
    monkeypatch.setenv("FR24_TEST_TOKEN", "test-token")
    t = FakeTransport()
    route = _chain(tmp_path, t).resolve(
        "ASA999", HEX, AC_LAT, AC_LON, CFG, home=HOME, now=NOW)
    assert route == {"origin": None, "dest": None, "source": None}
    # ... and the null is cached briefly: a re-ask inside the
    # window costs no new network.
    calls = len(t.calls)
    _chain(tmp_path, t).resolve("ASA999", HEX, AC_LAT, AC_LON, CFG,
                                home=HOME, now=NOW + 60)
    # A fresh chain object shares only the file caches; the hex
    # null entry is one of them.
    assert len(t.calls) == calls


def test_sector_bounds_cover_home():
    n, s, w, e = (float(x) for x in
                  fr24.sector_bounds(HOME[0], HOME[1], 30.0).split(","))
    assert n > HOME[0] > s and e > HOME[1] > w


def test_adsbdb_callsign_shape():
    assert adsbdb.is_airline_callsign("ASA123")
    assert adsbdb.is_airline_callsign("DLH2AB")
    assert not adsbdb.is_airline_callsign("N12345")
    assert not adsbdb.is_airline_callsign("FDX")     # no flight number
    assert adsbdb.parse_flightroute(
        {"response": {"flightroute": {
            "origin": {"icao_code": "KSEA"},
            "destination": {"icao_code": "KPDX"}}}}) == ("KSEA", "KPDX")
    assert adsbdb.parse_flightroute({}) == (None, None)


def test_source_names_the_producing_step(tmp_path, monkeypatch):
    monkeypatch.setenv("FR24_TEST_TOKEN", "test-token")
    t = FakeTransport(
        fr24_rows=[{"hex": HEX, "orig_icao": "KSEA",
                    "dest_icao": "KPDX"}],
        adsbdb_route=("KSEA", "KGEG"),
        opensky_flights=[_os_flight("KSEA", "KBOI")])
    route = _chain(tmp_path, t).resolve(
        "ASA999", HEX, AC_LAT, AC_LON, CFG, home=HOME, now=NOW)
    assert route["source"] == "fr24"


def test_source_adsbdb_and_opensky(tmp_path, monkeypatch):
    monkeypatch.setenv("FR24_TEST_TOKEN", "test-token")
    t = FakeTransport(adsbdb_route=("KSEA", "KGEG"),
                      opensky_flights=[_os_flight("KSEA", "KBOI")])
    route = _chain(tmp_path, t).resolve(
        "ASA999", HEX, AC_LAT, AC_LON, CFG, home=HOME, now=NOW)
    assert route["source"] == "adsbdb"
    t2 = FakeTransport(opensky_flights=[_os_flight("KSEA", "KPDX")])
    route2 = _chain(tmp_path / "second", t2).resolve(
        "ASA999", HEX, AC_LAT, AC_LON, CFG, home=HOME, now=NOW)
    assert route2["source"] == "opensky"


def test_source_survives_the_chain_cache(tmp_path, monkeypatch):
    monkeypatch.setenv("FR24_TEST_TOKEN", "test-token")
    t = FakeTransport(
        fr24_rows=[{"hex": HEX, "orig_icao": "KSEA",
                    "dest_icao": "KPDX"}])
    chain = _chain(tmp_path, t)
    chain.resolve("ASA999", HEX, AC_LAT, AC_LON, CFG, home=HOME,
                  now=NOW)
    calls = len(t.calls)
    again = chain.resolve("ASA999", HEX, AC_LAT, AC_LON, CFG,
                          home=HOME, now=NOW + 3600)
    assert again["source"] == "fr24"     # not a generic "cache"
    assert len(t.calls) == calls
