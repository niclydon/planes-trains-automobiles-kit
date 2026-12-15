"""Blurb tests for flights/blurbs.py + flights/operator_stories.py
integration.

Fixtures are the fictional worked example's sky: a harbour tour
operator over the Seattle example home, a privately owned Cessna,
and the kit's own example stories file. Pinned here: the
deterministic composer uses dossier facts only, the individual-
owner privacy rule (the registry name never reaches a blurb),
tier-2 stories enter only through the governed loader and never
for an individual, the polish validator's number/name/role
gates, and the draft fallback on every polish failure.
"""
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from flights import blurbs, operator_stories

EXAMPLE_STORIES = os.path.join(
    os.path.dirname(__file__), "..", "src", "flights",
    "operator_stories.example.json")

REGISTRY_CORP = {"name": "HARBOR AIR TOURS LLC", "mfr": "CESSNA",
                 "model": "208B", "type_acft": "5", "year": "2019",
                 "type_reg": "3"}
REGISTRY_INDIV = {"name": "SMITH JOHN A", "mfr": "CESSNA",
                  "model": "172S", "type_acft": "5", "year": "2004",
                  "type_reg": "1"}


def _tour_ac(**kw):
    ac = {"hex": "a1b2c3", "callsign": "HBR204", "registration": "N204HT",
          "type_code": "C208", "type_desc": "Cessna 208B Grand Caravan",
          "route": {"origin": {"icao": "KSEA", "iata": "SEA"},
                    "dest": {"icao": "KFRD", "iata": "FRD"}},
          "altitude_ft": 2500, "dist_km": 6.4, "ground_speed_kt": 140,
          "heading_deg": 180, "operator_display": "HARBOR AIR TOURS",
          "operator_role": "TOUR", "is_helicopter": False,
          "cool_reasons": ["below 3000 ft"]}
    ac.update(kw)
    return ac


def _indiv_ac(**kw):
    ac = {"hex": "a9z8y7", "callsign": "N999ZZ", "registration": "N999ZZ",
          "type_code": "C172", "type_desc": "Cessna 172S Skyhawk",
          "route": {"origin": None, "dest": None},
          "altitude_ft": 1800, "dist_km": 3.1, "ground_speed_kt": 95,
          "heading_deg": 90, "operator_display": "Smith John A",
          "operator_role": None, "is_helicopter": False,
          "cool_reasons": ["within 2 km"]}
    ac.update(kw)
    return ac


def test_dossier_operator_and_route():
    d = blurbs.build_dossier(_tour_ac(), registry=REGISTRY_CORP)
    assert d["operator_display"] == "HARBOR AIR TOURS"
    assert d["operator_role"] == "TOUR"
    assert d["individual"] is False
    assert d["origin"] == "SEA" and d["destination"] == "FRD"
    assert d["registry_mfr_model"] == "CESSNA 208B"
    text = blurbs.compose_blurb(d)
    assert "Harbor Air Tours" in text
    assert "sightseeing tour flying" in text
    assert "SEA to FRD" in text
    assert "2,500 ft" in text


def test_compose_is_deterministic():
    d = blurbs.build_dossier(_tour_ac(), registry=REGISTRY_CORP)
    assert blurbs.compose_blurb(d) == blurbs.compose_blurb(d)


def test_individual_owner_never_named():
    d = blurbs.build_dossier(_indiv_ac(), registry=REGISTRY_INDIV)
    assert d["individual"] is True
    assert d["operator_display"] is None
    text = blurbs.compose_blurb(d)
    assert "smith" not in text.lower()
    assert "privately flown" in text
    assert "SMITH" not in blurbs.stat_line(d)


def test_story_sentence_from_example_file():
    data = operator_stories.load_stories(EXAMPLE_STORIES)
    story = operator_stories.story_for(display="HARBOR AIR TOURS",
                                       data=data)
    assert story is not None
    d = blurbs.build_dossier(_tour_ac(), registry=REGISTRY_CORP,
                             story=story)
    text = blurbs.compose_blurb(d)
    assert "worked-example operator" in text
    assert "operator_stories" in d["tiers"]


def test_story_suppressed_for_individual():
    data = operator_stories.load_stories(EXAMPLE_STORIES)
    ac = _indiv_ac(operator_display="HARBOR AIR TOURS")
    story = operator_stories.story_for(
        display="HARBOR AIR TOURS", individual=True, data=data)
    assert story is None
    d = blurbs.build_dossier(ac, registry=REGISTRY_INDIV, story=story)
    assert d["operator_story_text"] is None
    assert "worked-example" not in blurbs.compose_blurb(d)


def test_stat_line_and_track_memory():
    d = blurbs.build_dossier(
        _tour_ac(), registry=REGISTRY_CORP,
        track={"first_seen": 1000.0, "last_seen": 1600.0,
               "min_dist_km": 4.2})
    assert d["in_sector_min"] == 10
    assert blurbs.stat_line(d) == \
        "IN SECTOR 10 MIN THIS PASS · CLOSEST 4.2 KM"
    assert "held it for 10 minutes" in blurbs.compose_blurb(d)


def test_ledger_sentence_only_for_repeat_visitors():
    d1 = blurbs.build_dossier(_tour_ac(), registry=REGISTRY_CORP,
                              ledger={"appearances_30d": 1})
    assert "passes in the last 30 days" not in blurbs.compose_blurb(d1)
    d3 = blurbs.build_dossier(_tour_ac(), registry=REGISTRY_CORP,
                              ledger={"appearances_30d": 3})
    assert "on 3 passes in the last 30 days" in blurbs.compose_blurb(d3)


def test_ordered_cool_and_spotlight_rotation():
    state = {
        "aircraft": [
            _tour_ac(),
            _indiv_ac(),
            {"hex": "ffffff", "callsign": "DAL1", "type_code": "A339",
             "dist_km": 20.0, "route": {"origin": None, "dest": None},
             "cool_reasons": []},
        ],
        "alerts": [
            {"hex": "a1b2c3", "reasons": ["below 3000 ft"]},
            {"hex": "a9z8y7", "reasons": ["within 2 km"]},
            {"hex": "ffffff", "reasons": ["widebody"]},
        ],
    }
    cool = blurbs.ordered_cool(state)
    # within-2km ranks first, then the widebody, then below-ft
    assert [a["hex"] for a in cool] == ["a9z8y7", "ffffff", "a1b2c3"]
    payload = blurbs.build_payload(state, now=1000.0)
    assert payload["order"] == ["a9z8y7", "ffffff", "a1b2c3"]
    first = blurbs.spotlight(payload, now=0.0)
    second = blurbs.spotlight(payload, now=40.0)
    third = blurbs.spotlight(payload, now=120.0)
    assert first["dossier"]["hex"] == "a9z8y7"
    assert second["dossier"]["hex"] == "ffffff"
    assert third["dossier"]["hex"] == "a9z8y7"
    assert blurbs.spotlight({"order": [], "by_hex": {}}, now=0.0) is None


def test_build_payload_uses_registry_lookup_for_privacy():
    state = {"aircraft": [_indiv_ac()],
             "alerts": [{"hex": "a9z8y7", "reasons": ["within 2 km"]}]}
    payload = blurbs.build_payload(
        state, registry_lookup=lambda tail: REGISTRY_INDIV, now=5.0)
    entry = payload["by_hex"]["a9z8y7"]
    assert entry["dossier"]["individual"] is True
    assert "smith" not in entry["blurb"].lower()
    assert entry["polish_status"] == "draft"


def _context(stale=False):
    return {
        "weather": {"station": "KZZZ", "stale": stale,
                    "fetched_at": 1700000000,
                    "metar": {"wind_dir_deg": 320, "wind_kt": 18,
                              "gust_kt": 26, "visibility_mi": 10,
                              "ceiling_ft": None, "cover": "CLR",
                              "flight_category": "VFR", "temp_c": 8}},
        "runway_config": {"flow": "north", "confidence": "high",
                          "arrival_runways": ["01", "09"],
                          "departure_runways": ["19"]},
        "airport_status": {"summary": "no programs in effect",
                           "stale": False},
        "nws_alerts": [{"event": "Wind Advisory",
                        "expires": "2026-12-13T22:00:00Z"}],
    }


def test_context_lines_from_kit_context_shape():
    lines = blurbs.context_lines(_context(), airport_label="KZZZ")
    assert lines[0].startswith("KZZZ wind 320 at 18 kt gusting 26")
    assert "vis 10 mi" in lines[0] and "VFR" in lines[0]
    assert lines[1] == ("Derived flow north (high confidence) · "
                        "arrivals 01, 09 · departures 19")
    assert lines[2] == "FAA NAS, KZZZ: no programs in effect"
    assert lines[3].startswith("NWS: Wind Advisory until ")
    assert blurbs.context_lines(None) == []
    assert blurbs.context_lines({}) == []


def test_context_lines_label_stale_weather():
    lines = blurbs.context_lines(_context(stale=True),
                                 airport_label="KZZZ")
    assert lines[0].endswith("· STALE READING")


def test_facts_hash_ignores_heading_and_small_moves():
    d = blurbs.build_dossier(_tour_ac(), registry=REGISTRY_CORP)
    h1 = blurbs.facts_hash(d)
    d2 = dict(d, heading_deg=271, alt_ft=2590, distance_km=6.44)
    assert blurbs.facts_hash(d2) == h1
    d3 = dict(d, alt_ft=3900)
    assert blurbs.facts_hash(d3) != h1


def test_validate_polish_accepts_the_draft_itself():
    d = blurbs.build_dossier(_tour_ac(), registry=REGISTRY_CORP)
    draft = blurbs.compose_blurb(d)
    ok, reason = blurbs.validate_polish(draft, draft, d)
    assert ok, reason


def test_validate_polish_rejects_invented_number():
    d = blurbs.build_dossier(_tour_ac(), registry=REGISTRY_CORP)
    draft = blurbs.compose_blurb(d)
    bad = draft.replace("2,500 ft", "9,999 ft")
    ok, reason = blurbs.validate_polish(bad, draft, d)
    assert not ok and "unsupported number" in reason


def test_validate_polish_rejects_number_in_wrong_unit_context():
    d = blurbs.build_dossier(_tour_ac(), registry=REGISTRY_CORP)
    draft = blurbs.compose_blurb(d)
    # 2019 is the registry year (unitless); attaching it to feet
    # must fail even though the bare number is a fact.
    bad = draft + " It cruises at 2019 ft."
    ok, reason = blurbs.validate_polish(bad, draft, d)
    assert not ok


def test_validate_polish_rejects_forbidden_owner_name():
    d = blurbs.build_dossier(_indiv_ac(), registry=REGISTRY_INDIV)
    draft = blurbs.compose_blurb(d)
    bad = draft.replace("privately flown", "flown by Smith")
    ok, reason = blurbs.validate_polish(
        bad, draft, d, forbidden_names=["Smith John A"])
    assert not ok and "forbidden name" in reason


def test_validate_polish_rejects_other_roles_words():
    d = blurbs.build_dossier(_tour_ac(), registry=REGISTRY_CORP)
    draft = blurbs.compose_blurb(d)
    bad = draft.replace("sightseeing tour flying", "charter flying")
    ok, _reason = blurbs.validate_polish(bad, draft, d)
    assert not ok


def test_polish_blurb_fallbacks():
    d = blurbs.build_dossier(_tour_ac(), registry=REGISTRY_CORP)
    draft = blurbs.compose_blurb(d)
    text, status, _ = blurbs.polish_blurb(d, draft)
    assert (text, status) == (draft, "draft")

    def boom(messages):
        raise RuntimeError("endpoint down")
    text, status, reason = blurbs.polish_blurb(d, draft, post_fn=boom)
    assert (text, status) == (draft, "draft-fallback")
    assert "model error" in reason

    def invent(messages):
        return draft.replace("2,500 ft", "9,999 ft")
    text, status, reason = blurbs.polish_blurb(d, draft, post_fn=invent)
    assert (text, status) == (draft, "draft-fallback")
    assert "validator" in reason

    def echo(messages):
        return draft
    text, status, _ = blurbs.polish_blurb(d, draft, post_fn=echo)
    assert (text, status) == (draft, "polished")


def test_example_stories_file_is_valid_json():
    with open(EXAMPLE_STORIES) as f:
        data = json.load(f)
    assert data["operators"]["harbor-air-tours"]["status"] == "verified"
