"""Tests for the display package: sinks, show requests, player helpers.

The player itself is exercised only through its pure helpers
here (fallback frames, state loading); a full --once smoke run
belongs to the repo smoke test once the render package lands.
"""
import io
import json
import os
import sys
import time

import pytest
from PIL import Image

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from common.surface import Surface
from display import player
from display.show import read_show_request, write_show_request
from display.sinks import FileSink, HttpSink, TextSink, make_sink


def make_surface(tmp_path, **overrides):
    raw = {"name": "test-panel", "width_px": 320, "height_px": 240}
    raw.update(overrides)
    return Surface(raw)


def cfg_for(tmp_path):
    return {"_path": str(tmp_path / "config.yaml")}


def png_bytes(size=(320, 240), color=(20, 30, 40)):
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, format="PNG")
    return buf.getvalue()


# ------------------------------------------------------------- sinks --

def test_make_sink_dispatch(tmp_path):
    cfg = cfg_for(tmp_path)
    f = make_sink(make_surface(tmp_path, sink={"type": "file",
                                               "path": "out/a.png"}), cfg)
    assert isinstance(f, FileSink)
    t = make_sink(make_surface(tmp_path, sink={"type": "textfile",
                                               "path": "out/a.txt"}), cfg)
    assert isinstance(t, TextSink)
    h = make_sink(make_surface(
        tmp_path, sink={"type": "http", "url": "http://127.0.0.1:9"}), cfg)
    assert isinstance(h, HttpSink)


def test_make_sink_rejects_unknown_type(tmp_path):
    with pytest.raises(ValueError):
        make_sink(make_surface(tmp_path, sink={"type": "smoke-signal"}),
                  cfg_for(tmp_path))


def test_make_sink_http_requires_url(tmp_path):
    with pytest.raises(ValueError):
        make_sink(make_surface(tmp_path, sink={"type": "http"}),
                  cfg_for(tmp_path))


def test_file_sink_writes_readable_png_atomically(tmp_path):
    path = tmp_path / "frames" / "panel.png"
    sink = FileSink("test-panel", str(path))
    assert sink.push_image(png_bytes()) is True
    with open(path, "rb") as fh:
        img = Image.open(fh)
        img.load()
    assert img.format == "PNG" and img.size == (320, 240)
    # The atomic write leaves no tmp file behind.
    assert not os.path.exists(str(path) + ".tmp")


def test_file_sink_default_path_uses_surface_name(tmp_path):
    sink = make_sink(make_surface(tmp_path, sink={"type": "file"}),
                     cfg_for(tmp_path))
    assert sink.path.endswith(os.path.join("frames", "test-panel.png"))


def test_text_sink_writes_lines(tmp_path):
    path = tmp_path / "frames" / "ticker.txt"
    sink = TextSink("ticker", str(path))
    assert sink.push_text(["NEXT TRAIN 4 MIN", "SKY CLEAR"]) is True
    assert path.read_text() == "NEXT TRAIN 4 MIN\nSKY CLEAR\n"
    # Images are refused, not raised.
    assert sink.push_image(png_bytes()) is False


def test_http_sink_failure_is_reported_not_raised(tmp_path):
    # Nothing listens on port 9; every call must fail soft.
    sink = HttpSink("test-panel", "http://127.0.0.1:9", timeout_s=1)
    assert sink.push_image(png_bytes()) is False
    assert sink.post_alert(png_bytes()) is False
    assert sink.clear_alert() is False
    assert sink.device_status() is None


def test_base_sink_defaults_are_noops(tmp_path):
    sink = make_sink(make_surface(tmp_path, sink={"type": "file",
                                                  "path": "x.png"}),
                     cfg_for(tmp_path))
    assert sink.push_text(["hello"]) is False
    assert sink.post_alert(png_bytes()) is False
    assert sink.clear_alert() is False
    assert sink.device_status() is None


# ------------------------------------------------------ show requests --

def test_show_request_roundtrip(tmp_path):
    data_dir = str(tmp_path / "data")
    req = write_show_request(data_dir, surface="main-panel",
                             view="rail", seconds=120)
    got = read_show_request(data_dir, now=time.time())
    assert got is not None
    assert got["surface"] == "main-panel" and got["view"] == "rail"
    assert got["expires"] == req["expires"]


def test_show_request_defaults(tmp_path):
    data_dir = str(tmp_path / "data")
    write_show_request(data_dir)
    got = read_show_request(data_dir, now=time.time())
    assert got["surface"] == "all" and got["view"] == "sky"


def test_show_request_expired_is_none_and_removed(tmp_path):
    data_dir = str(tmp_path / "data")
    write_show_request(data_dir, view="sky", seconds=10)
    path = os.path.join(data_dir, "show_request.json")
    assert os.path.exists(path)
    assert read_show_request(data_dir, now=time.time() + 11) is None
    assert not os.path.exists(path)


def test_show_request_missing_and_malformed(tmp_path):
    data_dir = str(tmp_path / "data")
    assert read_show_request(data_dir, now=time.time()) is None
    os.makedirs(data_dir)
    with open(os.path.join(data_dir, "show_request.json"), "w") as fh:
        fh.write("{not json")
    assert read_show_request(data_dir, now=time.time()) is None
    with open(os.path.join(data_dir, "show_request.json"), "w") as fh:
        json.dump({"surface": "x", "view": "hologram",
                   "expires": time.time() + 60}, fh)
    assert read_show_request(data_dir, now=time.time()) is None


def test_show_request_rejects_bad_view(tmp_path):
    with pytest.raises(ValueError):
        write_show_request(str(tmp_path / "data"), view="hologram")


# ------------------------------------------------------------ player --

def test_fallback_frame_matches_surface_size(tmp_path):
    surface = make_surface(tmp_path)
    img = player.fallback_frame(surface, "BASEMAP MISSING - run render.basemap")
    assert img.size == (320, 240)
    assert img.mode == "RGB"
    # Not a blank frame: something was drawn on the dark ground.
    assert any(hi > lo for lo, hi in img.getextrema())


def test_fallback_frame_portrait(tmp_path):
    surface = Surface({"name": "desk", "width_px": 240, "height_px": 320})
    img = player.fallback_frame(surface, "WAITING FOR DATA")
    assert img.size == (240, 320)


def test_text_frame_clips_to_surface(tmp_path):
    surface = make_surface(tmp_path)
    img = player.text_frame(surface, ["LINE %d" % i for i in range(500)])
    assert img.size == (320, 240)


def test_load_state(tmp_path):
    assert player.load_state(str(tmp_path)) is None
    with open(tmp_path / "state.json", "w") as fh:
        json.dump({"aircraft": [], "alerts": []}, fh)
    state = player.load_state(str(tmp_path))
    assert state == {"aircraft": [], "alerts": []}
    with open(tmp_path / "state.json", "w") as fh:
        fh.write("[1, 2, 3]")
    assert player.load_state(str(tmp_path)) is None


def test_newest_alert_picks_latest(tmp_path):
    state = {"alerts": [{"hex": "a", "at": 100.0},
                        {"hex": "b", "at": 250.0},
                        {"hex": "c", "at": 200.0}]}
    assert player._newest_alert(state)["hex"] == "b"
    assert player._newest_alert({"alerts": []}) is None
    assert player._newest_alert({}) is None
    iso = {"alerts": [{"hex": "a", "at": "2026-01-01T00:00:00+00:00"},
                      {"hex": "b", "at": "2026-01-01T01:00:00+00:00"}]}
    assert player._newest_alert(iso)["hex"] == "b"


def test_normalize_board_unwraps_stops_and_minutes():
    from display.player import normalize_board
    raw = {"stops": [{"stop_id": "s1", "label": "Central",
                      "departures": [{"route": "1", "headsign": "North",
                                       "minutes_from_now": 4,
                                       "realtime": True}]}]}
    board = normalize_board(raw)
    assert board[0]["label"] == "Central"
    assert board[0]["departures"][0]["minutes"] == 4
    assert normalize_board({"board": []}) == []
    assert normalize_board([]) == []
