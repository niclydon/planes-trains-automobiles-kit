"""Enrichment tests for flights/enrich.py and the FAA index builder.

Fixtures are tiny and fictional: a three-row registry release
built through the real builder, and a two-entry operators file.
The order pinned here is the module's contract: curated tail,
then hex block, then curated name pattern, then the cleaned
registry (or feed-supplied) name; placeholders and total
absence resolve to None, never to an invented identity.
"""
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from flights import build_faa_index, enrich

MASTER = """N-NUMBER,NAME,MFR MDL CODE,TYPE AIRCRAFT,YEAR MFR,TYPE REGISTRANT
12345,ACME AIR AMBULANCE INC,7101603,5,2015,2
99999,DOE JOHN A,,4,2001,1
77777,REGISTRATION PENDING,,5,,2
"""

ACFTREF = """CODE,MFR,MODEL,TYPE-ACFT
7101603,CESSNA,208,1
"""

OPERATORS = {
    "by_tail": {"N54321": {"display": "HARBOR AIR TOURS",
                           "role": "TOUR"}},
    "patterns": [{"match": "AIR AMBULANCE", "role": "MEDEVAC"},
                 {"match": "FLIGHT SCHOOL",
                  "role": "FLIGHT TRAINING"}],
}


def _enricher(tmp_path):
    master = tmp_path / "MASTER.txt"
    acftref = tmp_path / "ACFTREF.txt"
    master.write_text(MASTER)
    acftref.write_text(ACFTREF)
    db = str(tmp_path / "faa_index.db")
    n = build_faa_index.build(str(master), str(acftref), db)
    assert n == 3
    ops = tmp_path / "operators.json"
    ops.write_text(json.dumps(OPERATORS))
    return enrich.Enricher(operators_path=str(ops), db_path=db)


def test_curated_tail_wins(tmp_path):
    e = _enricher(tmp_path)
    got = e.enrich(registration="N54321")
    assert got == {"display": "HARBOR AIR TOURS", "role": "TOUR",
                   "source": "operators"}


def test_pattern_over_registry_name(tmp_path):
    e = _enricher(tmp_path)
    got = e.enrich(registration="N12345")
    # INC stripped by the cleaner; role from the pattern only.
    assert got == {"display": "ACME AIR AMBULANCE",
                   "role": "MEDEVAC", "source": "pattern"}


def test_registry_individual_title_case_no_role(tmp_path):
    e = _enricher(tmp_path)
    got = e.enrich(registration="N99999")
    assert got["display"] == "Doe John A"
    assert got["role"] is None and got["source"] == "registry"


def test_placeholder_row_is_no_identity(tmp_path):
    e = _enricher(tmp_path)
    assert e.enrich(registration="N77777") is None


def test_hexblock_military(tmp_path):
    e = _enricher(tmp_path)
    got = e.enrich(hexid="ae1234")
    assert got == {"display": "US MILITARY", "role": "MILITARY",
                   "source": "hexblock"}


def test_own_op_fallback(tmp_path):
    e = _enricher(tmp_path)
    got = e.enrich(own_op="CASCADE FLIGHT SCHOOL LLC")
    assert got["display"] == "CASCADE FLIGHT SCHOOL"
    assert got["role"] == "FLIGHT TRAINING"
    assert got["source"] == "pattern"
    got = e.enrich(own_op="MYSTERY AIR LLC")
    assert got == {"display": "MYSTERY AIR", "role": None,
                   "source": "ownop"}


def test_missing_files_degrade_to_none(tmp_path):
    e = enrich.Enricher(operators_path=str(tmp_path / "no.json"),
                        db_path=str(tmp_path / "no.db"))
    assert e.enrich(registration="N12345") is None
    assert e.enrich() is None


def test_tail_found_via_callsign(tmp_path):
    e = _enricher(tmp_path)
    got = e.enrich(callsign="N12345")
    assert got is not None and got["source"] == "pattern"


def test_clean_name():
    assert enrich.clean_name("ACME AIR INC") == "ACME AIR"
    assert enrich.clean_name("ABC CO INC") == "ABC"
    assert enrich.clean_name("X LLC") == "X"
    assert enrich.clean_name("Doe John A",
                             individual=True) == "Doe John A"
