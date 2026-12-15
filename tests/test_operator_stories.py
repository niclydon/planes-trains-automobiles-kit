"""Operator-story governance tests for flights/operator_stories.py.

The loader is the gate between offline research and the panel:
pinned here are the fail-closed rules (verified + provenanced +
fresh or nothing), the recorded-absent pattern, and the hard
rule that an individual owner is never served a story. All data
is the kit's fictional example or hand-built fixtures.
"""
import datetime
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from flights import operator_stories

EXAMPLE = os.path.join(
    os.path.dirname(__file__), "..", "src", "flights",
    "operator_stories.example.json")
TODAY = datetime.date(2026, 12, 15)


def _entry(**kw):
    e = {"display": "HARBOR AIR TOURS",
         "match": {"displays": ["HARBOR AIR TOURS"],
                   "callsign_prefixes": ["HBR"]},
         "status": "verified", "researched": "2026-12-01",
         "claims": [{"text": "A researched fact about the operator",
                     "status": "verified", "confidence": "high",
                     "sources": [{"name": "Operator site",
                                  "url": "https://example.org/about",
                                  "retrieved": "2026-12-01",
                                  "status": "ok"}]}]}
    e.update(kw)
    return e


def _data(entry=None, **kw):
    d = {"version": 1, "stale_after_days": 180,
         "operators": {"harbor-air-tours": entry or _entry()}}
    d.update(kw)
    return d


def test_example_file_validates_clean():
    data = operator_stories.load_stories(EXAMPLE)
    assert operator_stories.validate_stories(data) == []


def test_verified_fresh_story_is_served():
    story = operator_stories.story_for(
        display="Harbor Air Tours", today=TODAY, data=_data())
    assert story is not None
    assert story["text"] == "A researched fact about the operator."
    assert story["claims"][0]["confidence"] == "high"


def test_callsign_prefix_match():
    story = operator_stories.story_for(
        callsign="HBR204", today=TODAY, data=_data())
    assert story is not None


def test_individual_is_never_served():
    assert operator_stories.story_for(
        display="HARBOR AIR TOURS", individual=True,
        today=TODAY, data=_data()) is None


def test_absent_and_thin_are_not_served():
    absent = _entry(status="absent", claims=[],
                    note="A generic summary adds nothing.")
    assert operator_stories.story_for(
        display="HARBOR AIR TOURS", today=TODAY,
        data=_data(absent)) is None
    thin = _entry(status="thin", claims=[],
                  note="One unsourced blog post; not solid.")
    assert operator_stories.story_for(
        display="HARBOR AIR TOURS", today=TODAY,
        data=_data(thin)) is None


def test_stale_research_is_not_served():
    old = _entry(researched="2026-01-01")
    assert operator_stories.is_stale(old, today=TODAY, data=_data())
    assert operator_stories.story_for(
        display="HARBOR AIR TOURS", today=TODAY,
        data=_data(old)) is None


def test_provenance_gap_fails_closed():
    claim = {"text": "An unsourced claim", "status": "verified",
             "confidence": "high", "sources": []}
    bad = _entry(claims=[claim])
    problems = operator_stories.validate_stories(_data(bad))
    assert any("no sources" in p for p in problems)
    assert operator_stories.story_for(
        display="HARBOR AIR TOURS", today=TODAY,
        data=_data(bad)) is None


def test_missing_file_means_no_stories():
    data = operator_stories.load_stories("/nonexistent/stories.json")
    assert data == {"version": 1, "operators": {}}
    assert operator_stories.story_for(
        display="HARBOR AIR TOURS", today=TODAY, data=data) is None
    assert operator_stories.story_for(
        display="HARBOR AIR TOURS") is None


def test_unknown_operator_is_absent():
    assert operator_stories.story_for(
        display="NO SUCH AIRLINE", today=TODAY, data=_data()) is None
