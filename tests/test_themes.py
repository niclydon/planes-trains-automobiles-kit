"""Theme tests for render/themes.py.

Pinned here: the NOAA sun-times approximation against the
fictional example home's real solstice/December sun (Seattle
figures, wide tolerances - the approximation is for theme
choice, not navigation), decide_theme's rule order including the
fresh-weather guard (a stale storm reading must not force the
night theme at midday), the override, the day/night palettes,
and basemap grading changing pixels without changing geometry.
"""
import datetime
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from PIL import Image

from common.surface import Surface
from render import themes
from render.palette import palette

LAT, LON, TZ = 47.579, -122.311, "America/Los_Angeles"


def _surface(**kw):
    raw = {"name": "big", "width_px": 1920, "height_px": 1080,
           "orientation": "landscape", "color": "full",
           "role": "primary-map", "min_type_px": 11,
           "layers": ["aircraft"], "density": "full", "alerts": "map"}
    raw.update(kw)
    return Surface(raw)


def _at(day, hh, mm=0):
    from zoneinfo import ZoneInfo
    return datetime.datetime(day.year, day.month, day.day, hh, mm,
                             tzinfo=ZoneInfo(TZ))


def _ctx(ceiling=None, vis=None, stale=False, fetched_at=None):
    return {"weather": {"station": "KSEA", "stale": stale,
                        "fetched_at": fetched_at,
                        "metar": {"ceiling_ft": ceiling,
                                  "visibility_mi": vis}}}


SUMMER = datetime.date(2026, 6, 21)
WINTER = datetime.date(2026, 12, 15)


def test_sun_times_summer_solstice():
    sr, ss = themes.sun_times(SUMMER, LAT, LON, TZ)
    assert (sr.hour, sr.minute) >= (5, 0) and (sr.hour, sr.minute) <= (5, 25)
    assert (ss.hour, ss.minute) >= (20, 55) and (ss.hour, ss.minute) <= (21, 25)


def test_sun_times_winter():
    sr, ss = themes.sun_times(WINTER, LAT, LON, TZ)
    assert (sr.hour, sr.minute) >= (7, 40) and (sr.hour, sr.minute) <= (8, 10)
    assert (ss.hour, ss.minute) >= (16, 5) and (ss.hour, ss.minute) <= (16, 35)


def test_decide_theme_day_core_and_night_core():
    noon = _at(SUMMER, 12)
    theme, why = themes.decide_theme(
        _ctx(ceiling=None, vis=10, fetched_at=noon.timestamp()),
        now=noon, lat=LAT, lon=LON, tz_name=TZ)
    assert theme == "day" and "rule=day-core" in why
    late = _at(SUMMER, 0, 30)
    theme, why = themes.decide_theme(
        _ctx(fetched_at=late.timestamp()), now=late,
        lat=LAT, lon=LON, tz_name=TZ)
    assert theme == "night" and "rule=night-core" in why


def test_decide_theme_midday_storm_goes_night():
    noon = _at(SUMMER, 12)
    theme, why = themes.decide_theme(
        _ctx(ceiling=800, vis=2, fetched_at=noon.timestamp()),
        now=noon, lat=LAT, lon=LON, tz_name=TZ)
    assert theme == "night" and "rule=storm-dark" in why


def test_decide_theme_stale_storm_cannot_move_the_switch():
    noon = _at(SUMMER, 12)
    theme, why = themes.decide_theme(
        _ctx(ceiling=800, vis=2, stale=True,
             fetched_at=noon.timestamp()),
        now=noon, lat=LAT, lon=LON, tz_name=TZ)
    assert theme == "day" and "rule=day-core" in why
    assert "wx_fresh False" in why


def test_decide_theme_old_weather_cannot_move_the_switch():
    noon = _at(SUMMER, 12)
    theme, _why = themes.decide_theme(
        _ctx(ceiling=800, vis=2, fetched_at=noon.timestamp() - 7200),
        now=noon, lat=LAT, lon=LON, tz_name=TZ)
    assert theme == "day"


def test_decide_theme_edge_dark_sky():
    sr, _ss = themes.sun_times(SUMMER, LAT, LON, TZ)
    edge = sr + datetime.timedelta(minutes=30)
    theme, why = themes.decide_theme(
        _ctx(ceiling=2000, vis=6, fetched_at=edge.timestamp()),
        now=edge, lat=LAT, lon=LON, tz_name=TZ)
    assert theme == "night" and "rule=edge-dark-sky" in why
    theme, why = themes.decide_theme(
        _ctx(ceiling=None, vis=10, fetched_at=edge.timestamp()),
        now=edge, lat=LAT, lon=LON, tz_name=TZ)
    assert theme == "day" and "rule=edge-clear" in why


def test_decide_theme_override_wins():
    noon = _at(SUMMER, 12)
    theme, why = themes.decide_theme(
        _ctx(), now=noon, lat=LAT, lon=LON, tz_name=TZ,
        override="night")
    assert theme == "night" and "override" in why


def test_themed_palette_day_and_night():
    s = _surface()
    night = themes.themed_palette(s, "night")
    day = themes.themed_palette(s, "day")
    assert night["text"] == palette(s)["text"]
    assert day["text"] == (17, 27, 41)
    assert night["chip_bg"] != day["chip_bg"]
    for pal in (night, day):
        for key in ("panel_bg", "panel_edge", "panel_text",
                    "panel_sub", "panel_accent", "panel_warn"):
            assert key in pal
    # unset theme = the night scheme
    assert themes.themed_palette(s, None)["text"] == night["text"]


def test_themed_palette_respects_surface_colour_mode():
    s = _surface(color="eink-grey")
    day = themes.themed_palette(s, "day")
    # the e-ink scheme governs the base colours even in day theme
    assert day["text"] == palette(s)["text"]


def _fake_osm():
    img = Image.new("RGB", (64, 64), (242, 239, 233))   # land
    for x in range(0, 32):                              # water block
        for y in range(64):
            img.putpixel((x, y), (170, 211, 242))
    for y in range(30, 34):                             # a road
        for x in range(64):
            img.putpixel((x, y), (255, 255, 255))
    return img


def test_grade_basemap_night_and_day():
    src = _fake_osm()
    night = themes.grade_basemap(src, "night")
    day = themes.grade_basemap(src, "day")
    assert night.size == day.size == src.size == (64, 64)
    # night: the water block goes deep navy, blue-dominant
    r, g, b = night.getpixel((8, 8))
    assert b > r and (r + g + b) < 200
    # night overall is much darker than the source
    def mean(img):
        px = list(img.getdata())
        return sum(sum(p) for p in px) / (len(px) * 3)
    assert mean(night) < mean(src) * 0.5
    # day: a gentle lift, not a darkening
    assert mean(day) >= mean(src)
    # the source is never mutated, and no theme = a copy
    assert src.getpixel((8, 8)) == (170, 211, 242)
    plain = themes.grade_basemap(src, None)
    assert plain.getpixel((8, 8)) == (170, 211, 242)
