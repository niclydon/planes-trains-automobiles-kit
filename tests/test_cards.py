"""Card-contract tests for display/cards.py.

Pinned here: the contract validator's exact limits, the sky
card built only from state the poller actually carries (title
from the closest alerting aircraft, no invented fields), and
the pusher's ttl-refresh throttling. No network: transports are
fakes, and no receiver exists in these tests because the kit
ships none.
"""
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from display import cards


def _good_card():
    return {"id": "sky-watch", "type": "inform", "kicker": "OVERHEAD",
            "title": "ASA123", "body": ["ASA123 B739 · SEA>PDX"],
            "surfaces": ["ten-foot"], "ttl_s": 180, "preempt": False}


def test_validate_accepts_good_card():
    assert cards.validate_card(_good_card())["id"] == "sky-watch"


@pytest.mark.parametrize("patch", [
    {"id": "Bad Id!"}, {"id": ""}, {"type": "shout"},
    {"kicker": "X" * 13}, {"title": ""}, {"title": "T" * 49},
    {"body": ["x"] * 7}, {"body": ["x" * 121]},
    {"surfaces": []}, {"surfaces": "ten-foot"}, {"ttl_s": 0},
    {"preempt": "yes"},
])
def test_validate_rejects(patch):
    card = _good_card()
    card.update(patch)
    with pytest.raises(cards.CardError):
        cards.validate_card(card)


STATE = {
    "alerts": [
        {"hex": "bbb222", "callsign": "UAL456",
         "reasons": ["widebody"], "at": 1.0},
        {"hex": "aaa111", "callsign": "ASA123",
         "reasons": ["low", "close"], "at": 1.0},
    ],
    "aircraft": [
        {"hex": "bbb222", "callsign": "UAL456", "type_code": "B77W",
         "route": {"origin": {"icao": "KSEA"}, "dest": {"icao": "KORD"}},
         "altitude_ft": 9000, "dist_km": 12.5,
         "operator_display": "UNITED", "operator_role": None},
        {"hex": "aaa111", "callsign": "ASA123", "type_code": "B739",
         "route": {"origin": {"icao": "KSEA"}, "dest": {"icao": "KPDX"}},
         "altitude_ft": 2400, "dist_km": 3.2,
         "operator_display": "ALASKA", "operator_role": None},
        {"hex": "ccc333", "callsign": "N99999", "type_code": "C172",
         "route": {"origin": None, "dest": None},
         "altitude_ft": 1500, "dist_km": 1.0,
         "operator_display": None, "operator_role": None},
    ],
}


def test_sky_card_from_state():
    card = cards.build_sky_card(STATE)
    assert card is not None
    cards.validate_card(card)
    # Title from the CLOSEST alerting aircraft, not the first listed.
    assert card["title"] == "ALASKA"
    assert card["body"][0].startswith("ASA123 B739")
    assert "SEA>PDX" not in card["body"][0]   # ICAO codes, as carried
    assert "KSEA>KPDX" in card["body"][0]
    assert "LOW PASS" in card["body"][0]


def test_sky_card_operator_when_no_route():
    state = {"alerts": [{"hex": "ccc333", "callsign": "N99999",
                         "reasons": ["helicopter"], "at": 1.0}],
             "aircraft": [dict(STATE["aircraft"][2],
                               operator_display="HARBOR AIR TOURS",
                               operator_role="TOUR")]}
    card = cards.build_sky_card(state)
    assert card["title"] == "HARBOR AIR TOURS"
    assert "HARBOR AIR TOURS (TOUR)" in card["body"][0]


def test_sky_card_none_without_alerts():
    assert cards.build_sky_card({"alerts": [], "aircraft": []}) is None
    assert cards.build_sky_card({}) is None
    assert cards.build_sky_card(None) is None


def test_pusher_throttles_and_posts():
    posts = []

    def fake_transport(url, payload, headers):
        posts.append((url, payload, headers))
        return 200

    pusher = cards.CardPusher("http://display.example/card",
                              secret="s3cret", transport=fake_transport,
                              post_interval_s=60)
    assert pusher.update(STATE, now=1000.0) == 200
    assert len(posts) == 1
    assert posts[0][2]["x-card-secret"] == "s3cret"
    assert pusher.update(STATE, now=1030.0) is None    # throttled
    assert len(posts) == 1
    assert pusher.update(STATE, now=1061.0) == 200     # ttl refresh
    assert len(posts) == 2
    quiet = {"alerts": [], "aircraft": []}
    assert pusher.update(quiet, now=1200.0) is None    # expires alone
    assert len(posts) == 2


def test_post_card_validates_before_sending():
    sent = []

    def fake_transport(url, payload, headers):
        sent.append(payload)
        return 200

    with pytest.raises(cards.CardError):
        cards.post_card("http://display.example/card",
                        {"id": "BAD ID"}, transport=fake_transport)
    assert sent == []


def test_load_card_pusher_config(monkeypatch):
    assert cards.load_card_pusher({}) is None
    assert cards.load_card_pusher(
        {"display": {"cards": {"endpoint": None}}}) is None
    monkeypatch.setenv("CARD_TEST_SECRET", "shh")
    pusher = cards.load_card_pusher({"display": {"cards": {
        "endpoint": "http://display.example/card",
        "secret_env": "CARD_TEST_SECRET"}}})
    assert pusher is not None and pusher.secret == "shh"
    assert pusher.endpoint == "http://display.example/card"
