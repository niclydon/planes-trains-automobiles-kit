"""Tests for the airport place-name index (flights/airport_index.py)
and its wiring into opensky.airport_ref.

The index data is the real generated file (OurAirports, public
domain); the pinned expectations below were read off that data,
not assumed. TXKF is the instructive case: the dataset's
municipality is Hamilton, the parish, and the kit ships the
general rule unmodified, so Hamilton is the correct kit answer;
a deployment that wants "Bermuda" adds it to its local OVERRIDES.
"""
import importlib.util
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src",
                                "flights"))

import airport_index
import opensky


# --- place_name: the display rules ---------------------------------------

def test_icao_code_resolves_to_municipality():
    assert airport_index.place_name("KSEA") == "Seattle"
    assert airport_index.place_name("KBOS") == "Boston"


def test_lowercase_and_whitespace_normalised():
    assert airport_index.place_name(" kbos ") == "Boston"


def test_iata_code_resolves_to_same_airport():
    rec = airport_index.lookup("BDA")
    assert rec is not None
    assert rec["icao"] == "TXKF"
    assert airport_index.place_name("BDA") == \
        airport_index.place_name("TXKF")


def test_general_rule_has_no_baked_in_override():
    # The dataset municipality for TXKF is Hamilton. The kit ships
    # the rule, not any one deployment's curation.
    assert airport_index.place_name("TXKF") == "Hamilton"
    assert airport_index.OVERRIDES == {}


def test_override_mechanism_wins_when_set_locally():
    airport_index.OVERRIDES["TXKF"] = "Bermuda"
    try:
        assert airport_index.place_name("TXKF") == "Bermuda"
    finally:
        airport_index.OVERRIDES.clear()


def test_iata_only_code_has_no_icao():
    rec = airport_index.lookup("UTK")
    assert rec is not None
    assert rec["icao"] is None
    assert airport_index.place_name("UTK") == "Utirik Island"


def test_missing_municipality_falls_back_to_trimmed_name():
    # AYAA is "Ama Airport" with no municipality on record.
    assert airport_index.place_name("AYAA") == "Ama"


def test_suffix_trimming_rules():
    assert airport_index._from_name("Springfield International "
                                    "Airport") == "Springfield"
    assert airport_index._from_name("International") is None
    assert airport_index._from_name("") is None
    assert airport_index._from_name(None) is None


def test_unknown_code_returns_none_never_a_guess():
    assert airport_index.lookup("ZZZZ") is None
    assert airport_index.place_name("ZZZZ") is None
    assert airport_index.place_name("") is None
    assert airport_index.place_name(None) is None


# --- airport_ref: the seam the renderers read -----------------------------

def test_airport_ref_uses_index_beyond_the_small_table():
    # TXKF is not in the built-in major-airport table; before the
    # index it rendered as a bare code with no city.
    ref = opensky.airport_ref("TXKF")
    assert ref["icao"] == "TXKF"
    assert ref["iata"] == "BDA"
    assert ref["city"] == "Hamilton"
    assert ref["name"] == "L.F. Wade International Airport"


def test_airport_ref_small_table_still_wins():
    ref = opensky.airport_ref("KSEA")
    assert ref["city"] == "Seattle"
    assert ref["name"] == "Seattle-Tacoma Intl"


def test_airport_ref_unknown_stays_bare():
    ref = opensky.airport_ref("ZZZZ")
    assert ref["icao"] == "ZZZZ"
    assert ref["name"] is None
    assert ref["city"] is None


# --- the builder refuses bad input ----------------------------------------

def _load_builder():
    path = os.path.join(os.path.dirname(__file__), "..", "scripts",
                        "build_airport_index.py")
    spec = importlib.util.spec_from_file_location("build_airport_index",
                                                  path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_builder_refuses_a_truncated_csv(tmp_path):
    bad = tmp_path / "airports.csv"
    bad.write_text("id,ident,icao_code,iata_code,name,municipality\n"
                   "1,KSEA,SEA,Seattle-Tacoma Intl,Seattle\n",
                   encoding="utf-8")
    builder = _load_builder()
    try:
        builder.build(str(bad))
    except SystemExit:
        pass
    else:
        raise AssertionError("builder accepted a truncated CSV")
