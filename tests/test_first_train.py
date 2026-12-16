"""First Train state-machine tests for display/first_train.py.

Pinned: fire once per local date, only after an observed
zero-train stretch of at least min_zero_s; the nearest train
to home is named when several appear in one frame; the card
shows for show_s and then retires; the read-only half surfaces
the fired card without ever firing one. All state lives in a
temp file; the clock is injected.
"""
import json
import os
import sys
from datetime import datetime
from zoneinfo import ZoneInfo

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from display import first_train

TZ = ZoneInfo("America/Los_Angeles")
HOME = (47.5, -122.3)


def ep(y, mo, d, h, mi=0):
    return datetime(y, mo, d, h, mi, tzinfo=TZ).timestamp()


def veh(lat, lon, line="1 Line", dest="Angle Lake"):
    return {"lat": lat, "lon": lon, "line_label": line,
            "destination": dest}


def tracker(path):
    return first_train.FirstTrainTracker(
        str(path), HOME, tz_name="America/Los_Angeles",
        min_zero_s=90 * 60, show_s=30 * 60)


def test_fires_after_overnight_zero_stretch(tmp_path):
    path = tmp_path / "ft.json"
    tr = tracker(path)
    t0 = ep(2026, 12, 15, 3, 0)
    assert tr.update([], now=t0) is None          # zero stretch starts
    assert tr.update([], now=t0 + 3600) is None    # still zero
    card = tr.update([veh(47.51, -122.31)], now=t0 + 5400 + 60)
    assert card is not None
    assert card["line"] == "1 Line" and card["dest"] == "Angle Lake"
    assert "AM" in card["time"] or "PM" in card["time"]


def test_no_fire_when_zero_stretch_too_short(tmp_path):
    tr = tracker(tmp_path / "ft.json")
    t0 = ep(2026, 12, 15, 12, 0)
    assert tr.update([], now=t0) is None
    # a train 30 minutes into the stretch: a midday gap, not
    # the day's first train
    assert tr.update([veh(47.51, -122.31)], now=t0 + 1800) is None
    # and the stretch restarts from the next zero frame
    assert tr.update([], now=t0 + 1900) is None
    card = tr.update([veh(47.51, -122.31)], now=t0 + 1900 + 5400)
    assert card is not None


def test_fires_once_and_retires_after_show_window(tmp_path):
    path = tmp_path / "ft.json"
    tr = tracker(path)
    t0 = ep(2026, 12, 15, 3, 0)
    tr.update([], now=t0)
    card = tr.update([veh(47.51, -122.31)], now=t0 + 5460)
    assert card is not None
    # still up 10 minutes later, same card
    again = tr.update([veh(47.52, -122.32)], now=t0 + 5460 + 600)
    assert again is not None and again["at"] == card["at"]
    # gone after the show window, and does not refire today
    assert tr.update([veh(47.52, -122.32)],
                     now=t0 + 5460 + 1801) is None
    assert tr.update([], now=t0 + 9000) is None
    assert tr.update([veh(47.51, -122.31)], now=t0 + 9600) is None


def test_nearest_train_is_named(tmp_path):
    tr = tracker(tmp_path / "ft.json")
    t0 = ep(2026, 12, 15, 3, 0)
    tr.update([], now=t0)
    far = veh(47.9, -122.6, line="Far Line", dest="Faraway")
    near = veh(47.51, -122.31, line="Near Line", dest="Nearby")
    card = tr.update([far, near], now=t0 + 5460)
    assert card["line"] == "Near Line" and card["dest"] == "Nearby"


def test_read_card_is_read_only(tmp_path):
    path = tmp_path / "ft.json"
    # no state file at all: no card, and no file created
    assert first_train.read_card(str(path), now=ep(2026, 12, 15, 5)) \
        is None
    assert not path.exists()
    tr = tracker(path)
    t0 = ep(2026, 12, 15, 3, 0)
    tr.update([], now=t0)
    card = tr.update([veh(47.51, -122.31)], now=t0 + 5460)
    got = first_train.read_card(str(path), now=t0 + 5460 + 60)
    assert got["line"] == card["line"]
    # past the show window the read-only half goes quiet too
    assert first_train.read_card(str(path), now=t0 + 5460 + 1801) \
        is None


def test_new_day_can_fire_again(tmp_path):
    path = tmp_path / "ft.json"
    tr = tracker(path)
    t0 = ep(2026, 12, 15, 3, 0)
    tr.update([], now=t0)
    assert tr.update([veh(47.51, -122.31)], now=t0 + 5460) is not None
    # next local day: a fresh zero stretch, a fresh card
    t1 = ep(2026, 12, 16, 2, 0)
    assert tr.update([], now=t1) is None
    card = tr.update([veh(47.51, -122.31)], now=t1 + 5460)
    assert card is not None


def test_state_file_shape(tmp_path):
    path = tmp_path / "ft.json"
    tr = tracker(path)
    t0 = ep(2026, 12, 15, 3, 0)
    tr.update([], now=t0)
    st = json.loads(path.read_text())
    assert st["date"] == "2026-12-15"
    assert st["zero_since"] == t0 and st["fired"] is None


def test_feed_carries_first_train_field(tmp_path):
    # build_feed stays pure: the card is passed in and carried
    # through verbatim; without one the field is None.
    import time as _time
    sys.path.insert(0, os.path.join(os.path.dirname(__file__),
                                    "..", "src"))
    from display import layered_feed
    card = {"line": "1 Line", "dest": "Angle Lake",
            "time": "5:04 AM PST", "at": 1000.0}
    feed = layered_feed.build_feed(
        {}, None, {"generated_at": _time.time(), "aircraft": []},
        [], {}, {}, lambda lat, lon: (0, 0), "night", "test",
        layered_feed.page_palette({}), "/basemap-night.png",
        layered_feed.OSM_CREDIT, None, first_train=card)
    assert feed["first_train"] == card
    feed = layered_feed.build_feed(
        {}, None, {"generated_at": _time.time(), "aircraft": []},
        [], {}, {}, lambda lat, lon: (0, 0), "night", "test",
        layered_feed.page_palette({}), "/basemap-night.png",
        layered_feed.OSM_CREDIT, None)
    assert feed["first_train"] is None
    # the page carries the card's furniture
    page = open(os.path.join(os.path.dirname(__file__), "..",
                             "src", "display", "layered.html")
                ).read()
    assert 'id="firsttrain"' in page and "f.first_train" in page
    # Right-rail flow: First Train sits between Next Train and
    # the scanner stack, so the cards cannot overlap.
    rail = page[page.index('id="rightrail"'):]
    assert rail.index('id="nexttrain"') < rail.index('id="firsttrain"') \
        < rail.index('id="scanneralerts"')
    assert page.count('top:96px') == 0
