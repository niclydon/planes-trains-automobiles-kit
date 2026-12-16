"""Context-block tests for flights/context.py.

Fixtures are recorded-shape payloads for a fictional airport
(KZZZ) and a fictional runway table (01/19, 09/27, 14/32).
Pinned here: the parsers' honesty (ceilings, derived flight
categories, placeholder-free NAS absence), the runway heuristic
labelled derived with confidence that degrades, and
build_context's per-source caching and failure isolation.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from flights import context

RUNWAYS = [
    {"end": "01", "heading_deg": 10, "length_ft": 9000},
    {"end": "19", "heading_deg": 190, "length_ft": 9000},
    {"end": "09", "heading_deg": 90, "length_ft": 7000},
    {"end": "27", "heading_deg": 270, "length_ft": 7000},
    {"end": "14", "heading_deg": 140, "length_ft": 6000},
    {"end": "32", "heading_deg": 320, "length_ft": 6000},
]

METAR_VFR = [{
    "icaoId": "KZZZ", "reportTime": "2026-12-13T18:00:00Z",
    "obsTime": 1765654800, "metarType": "METAR", "wdir": 320,
    "wspd": 18, "wgst": None, "visib": "10+", "clouds": [],
    "cover": "CLR", "fltCat": "VFR", "temp": 8, "dewp": 2,
    "altim": 1030.0, "rawOb": "KZZZ 131800Z 32018KT 10SM CLR 08/02 A3042",
}]

METAR_IFR = [{
    "icaoId": "KZZZ", "wdir": "VRB", "wspd": 3, "visib": 2.0,
    "clouds": [{"cover": "BKN", "base": 800}],
    "temp": 5, "dewp": 5, "altim": 1001.0, "rawOb": "KZZZ VRB03KT 2SM BKN008",
}]

TAF = [{
    "icaoId": "KZZZ", "issueTime": "2026-12-13T17:00:00Z",
    "validTimeFrom": 1765654800, "validTimeTo": 1765741200,
    "fcsts": [{"timeFrom": 1765654800, "timeTo": 1765676400,
               "fcstChange": None, "wdir": 320, "wspd": 18,
               "wgst": None, "visib": "10+", "clouds": []}],
    "rawTAF": "KZZZ TAF ...",
}]

NAS_WITH_ZZZ = """<?xml version="1.0"?>
<AIRPORT_STATUS_INFORMATION>
  <Update_Time>Dec 13 2026 18:00 GMT</Update_Time>
  <Delay_type><Name>Ground Delay Programs</Name>
    <Ground_Delay><ARPT>ZZZ</ARPT><Reason>WX / WIND</Reason>
      <Avg>45 minutes</Avg><Max>1 hour</Max></Ground_Delay>
    <Ground_Delay><ARPT>AAA</ARPT><Reason>OTHER</Reason>
      <Avg>30 minutes</Avg></Ground_Delay>
  </Delay_type>
  <Delay_type><Name>Ground Stop Programs</Name>
    <Ground_Stop><ARPT>ZZZ</ARPT><Reason>WX</Reason>
      <EndTime>19:30</EndTime></Ground_Stop>
  </Delay_type>
</AIRPORT_STATUS_INFORMATION>"""

NAS_WITHOUT_ZZZ = """<?xml version="1.0"?>
<AIRPORT_STATUS_INFORMATION>
  <Update_Time>Dec 13 2026 18:00 GMT</Update_Time>
  <Delay_type><Name>Ground Delay Programs</Name>
    <Ground_Delay><ARPT>AAA</ARPT><Reason>OTHER</Reason>
      <Avg>30 minutes</Avg></Ground_Delay>
  </Delay_type>
</AIRPORT_STATUS_INFORMATION>"""

NWS_ONE = {"features": [{"properties": {
    "event": "Wind Advisory", "severity": "Moderate",
    "headline": "Wind Advisory in effect until 22:00",
    "expires": "2026-12-13T22:00:00-08:00",
    "areaDesc": "Example County"}}]}


# --- METAR / TAF parsing -------------------------------------------

def test_metar_vfr():
    m = context.parse_metar(METAR_VFR)
    assert m["wind_dir_deg"] == 320 and m["wind_kt"] == 18
    assert m["visibility_mi"] == 10.0        # "10+" parses to 10
    assert m["ceiling_ft"] is None           # CLR: no ceiling
    assert m["flight_category"] == "VFR"
    assert m["altimeter_inhg"] == 30.42      # 1030 hPa converted


def test_metar_ifr_derived_category():
    m = context.parse_metar(METAR_IFR)
    assert m["wind_dir_deg"] is None         # VRB stays unknown
    assert m["ceiling_ft"] == 800            # lowest BKN base
    assert m["flight_category"] == "IFR"    # derived, no fltCat given


def test_metar_lifr_derivation():
    rows = [dict(METAR_IFR[0], clouds=[{"cover": "OVC", "base": 300}])]
    assert context.parse_metar(rows)["flight_category"] == "LIFR"


def test_metar_empty_rows():
    assert context.parse_metar([]) is None
    assert context.parse_metar(None) is None


def test_taf_periods():
    t = context.parse_taf(TAF)
    assert t["issued"] == "2026-12-13T17:00:00Z"
    assert len(t["periods"]) == 1
    assert t["periods"][0]["wind_dir_deg"] == 320
    assert context.parse_taf([]) is None


# --- runway derivation ----------------------------------------------

def test_flow_names():
    assert context.flow_name(40) == "northeast"
    assert context.flow_name(160) == "south"
    assert context.flow_name(320) == "northwest"
    assert context.flow_name(350) == "north"


def test_runway_config_northwest_flow():
    metar = context.parse_metar(METAR_VFR)   # 320 at 18
    rc = context.derive_runway_config(metar, RUNWAYS)
    assert rc["derived"] is True
    assert rc["flow"] == "northwest"
    assert rc["arrival_runways"] == ["32"]
    assert rc["departure_runways"] == ["01"]
    assert rc["confidence"] == "high"


def test_runway_config_south_flow():
    metar = dict(context.parse_metar(METAR_VFR),
                 wind_dir_deg=190, wind_kt=10)
    rc = context.derive_runway_config(metar, RUNWAYS)
    assert rc["flow"] == "south"
    assert rc["arrival_runways"] == ["19"]
    assert rc["confidence"] == "high"


def test_runway_config_calm_is_low_confidence():
    metar = dict(context.parse_metar(METAR_VFR),
                 wind_dir_deg=320, wind_kt=2)
    rc = context.derive_runway_config(metar, RUNWAYS)
    assert rc["confidence"] == "low" and rc["flow"] is None
    assert rc["arrival_runways"] == []


def test_runway_config_variable_wind():
    metar = context.parse_metar(METAR_IFR)   # VRB
    rc = context.derive_runway_config(metar, RUNWAYS)
    assert rc["confidence"] == "low" and rc["flow"] is None


def test_runway_config_no_table_says_so():
    rc = context.derive_runway_config(
        context.parse_metar(METAR_VFR), [])
    assert rc["confidence"] == "low"
    assert "no runway table" in rc["reason"]
    assert rc["derived"] is True            # still labelled


# --- NAS status -------------------------------------------------------

def test_nas_parses_only_our_airport():
    s = context.parse_nas_status(NAS_WITH_ZZZ, "ZZZ")
    assert s["programs_in_effect"] is True
    kinds = sorted(p["kind"] for p in s["programs"])
    assert kinds == ["Ground Delay Programs", "Ground Stop Programs"]
    gdp = [p for p in s["programs"]
           if p["kind"] == "Ground Delay Programs"][0]
    assert gdp["reason"] == "WX / WIND" and gdp["avg"] == "45 minutes"


def test_nas_absence_is_explicit():
    s = context.parse_nas_status(NAS_WITHOUT_ZZZ, "ZZZ")
    assert s["programs_in_effect"] is False
    assert s["summary"] == "no programs in effect"
    assert s["programs"] == []


# --- NWS alerts ---------------------------------------------------------

def test_nws_alerts():
    out = context.parse_nws_alerts(NWS_ONE)
    assert len(out) == 1
    assert out[0]["event"] == "Wind Advisory"
    assert out[0]["area"] == "Example County"
    assert context.parse_nws_alerts({"features": []}) == []


# --- the bundle ---------------------------------------------------------

CFG = {"home": {"lat": 47.5, "lon": -122.3},
       "airports": {"home_airport": "KZZZ", "runways": RUNWAYS},
       "context": {}}


def _fetchers(calls):
    def weather():
        calls["weather"] += 1
        return {"metar": METAR_VFR, "taf": TAF}

    def nas():
        calls["nas"] += 1
        return NAS_WITH_ZZZ

    def nws():
        calls["nws"] += 1
        return NWS_ONE

    return {"weather": weather, "nas": nas, "nws": nws}


def test_build_context_full(tmp_path):
    calls = {"weather": 0, "nas": 0, "nws": 0}
    ctx = context.build_context(CFG, str(tmp_path), now=1000.0,
                                fetchers=_fetchers(calls))
    assert ctx["errors"] == {}
    assert ctx["weather"]["station"] == "KZZZ"
    assert ctx["weather"]["metar"]["flight_category"] == "VFR"
    rc = ctx["runway_config"]
    assert rc["derived"] is True and rc["flow"] == "northwest"
    # NAS airport: the K is stripped for the FAA identifier.
    assert ctx["airport_status"]["airport"] == "ZZZ"
    assert ctx["airport_status"]["programs_in_effect"] is True
    assert ctx["nws_alerts"][0]["event"] == "Wind Advisory"
    assert ctx["fetched_at"]["weather"] == 1000.0


def test_build_context_caches_within_ttl(tmp_path):
    calls = {"weather": 0, "nas": 0, "nws": 0}
    f = _fetchers(calls)
    context.build_context(CFG, str(tmp_path), now=1000.0, fetchers=f)
    context.build_context(CFG, str(tmp_path), now=1100.0, fetchers=f)
    assert calls == {"weather": 1, "nas": 1, "nws": 1}


def test_build_context_failure_isolated(tmp_path):
    def boom():
        raise RuntimeError("source down")

    ctx = context.build_context(
        CFG, str(tmp_path), now=1000.0,
        fetchers={"weather": boom, "nas": boom, "nws": boom})
    assert ctx["weather"] is None and ctx["airport_status"] is None
    assert ctx["nws_alerts"] is None
    assert set(ctx["errors"]) == {"weather", "airport_status",
                                  "nws_alerts"}


def test_build_context_no_airport_configured(tmp_path):
    cfg = {"home": {"lat": 47.5, "lon": -122.3}, "airports": {}}
    ctx = context.build_context(cfg, str(tmp_path), now=1000.0,
                                fetchers=_fetchers(
                                    {"weather": 0, "nas": 0, "nws": 0}))
    assert ctx["weather"] is None
    assert "no home airport" in ctx["errors"]["weather"]


# --- TFRs -------------------------------------------------------------

TFR_ROWS = [
    {"notam_id": "4/0001", "type": "VIP", "state": "WA",
     "facility": "ZSE", "creation_date": "2026-12-13",
     "description": "Seattle, WA, Friday, December 13, 2026"},
    {"notam_id": "4/0002", "type": "HAZARDS", "state": "WA",
     "facility": "ZSE", "creation_date": "2026-12-13",
     "description": "Renton, WA - firefighting operations"},
    {"notam_id": "4/0003", "type": "VIP", "state": "OR",
     "facility": "ZSE", "creation_date": "2026-12-13",
     "description": "Seattle, WA, Friday, December 13, 2026"},
    {"notam_id": "4/0004", "type": "SECURITY", "state": "WA",
     "facility": "ZSE", "creation_date": "2026-12-13",
     "description": "  WA, Wednesday, December 11, 2026 statewide"},
    {"notam_id": "4/0005", "type": "VIP", "state": "WA",
     "facility": "ZSE", "creation_date": "2026-12-13",
     "description": "Spokane, WA, Friday, December 13, 2026"},
]

TFR_CFG = {"home": {"lat": 47.5, "lon": -122.3},
           "airports": {"home_airport": "KZZZ", "runways": RUNWAYS},
           "context": {"tfr": {"state": "WA",
                               "places": ["Seattle", "Renton"]}}}


def test_tfr_parse_filters_by_state_and_place():
    out = context.parse_tfr_list(TFR_ROWS, "WA", {"seattle", "renton"})
    assert [t["notam_id"] for t in out] == ["4/0001", "4/0002"]
    assert out[0]["place"] == "Seattle" and out[0]["type"] == "VIP"


def test_tfr_statewide_notice_is_not_a_place():
    assert context._tfr_place("  WA, Wednesday, ...", {"seattle"}) is None
    assert context._tfr_place("", {"seattle"}) is None
    assert context._tfr_place(None, {"seattle"}) is None


def test_build_context_with_tfr(tmp_path):
    calls = {"weather": 0, "nas": 0, "nws": 0}
    f = _fetchers(calls)
    f["tfr"] = lambda: TFR_ROWS
    ctx = context.build_context(TFR_CFG, str(tmp_path), now=1000.0,
                                fetchers=f)
    assert ctx["errors"] == {}
    assert ctx["tfr"]["active_total"] == 5
    assert [t["place"] for t in ctx["tfr"]["tfrs"]] == ["Seattle",
                                                        "Renton"]
    assert ctx["tfr"]["stale"] is False
    assert ctx["fetched_at"]["tfr"] == 1000.0


def test_build_context_tfr_unconfigured_is_silent(tmp_path):
    calls = {"weather": 0, "nas": 0, "nws": 0}
    ctx = context.build_context(CFG, str(tmp_path), now=1000.0,
                                fetchers=_fetchers(calls))
    assert ctx["tfr"] is None
    assert "tfr" not in ctx["errors"]


def test_build_context_tfr_failure_isolated(tmp_path):
    def boom():
        raise RuntimeError("tfr down")

    f = _fetchers({"weather": 0, "nas": 0, "nws": 0})
    f["tfr"] = boom
    ctx = context.build_context(TFR_CFG, str(tmp_path), now=1000.0,
                                fetchers=f)
    assert ctx["tfr"] is None
    assert "tfr down" in ctx["errors"]["tfr"]
    assert ctx["weather"] is not None
