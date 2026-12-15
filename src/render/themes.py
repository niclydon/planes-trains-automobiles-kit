#!/usr/bin/env python3
"""themes.py - day/night themes for the sky map.

Ported from the estate Skywatch renderer (Dec 2026), where the
v2 themes shipped first; see docs/narrative/2026-12-15-info-
panel-hires-themes-port.md.

Two complete palettes, one layout. The theme is chosen per frame
by decide_theme(): actual darkness for the date and moment (that
day's sunrise/sunset for home, computed with the NOAA solar
approximation - stdlib only, no network), moved by how dark the
home airport's sky actually is (the context block's METAR
ceiling/visibility). A config override ("day" / "night") always
wins; "auto" (or an unset display.theme, which the player treats
as the shipped dark scheme) is the player's choice - see
display/player.py.

Rules, in order (the why string names every input, so a wrong
theme is diagnosable from the frame log alone):
  storm-dark   inside daylight hours but a genuinely dark storm
               (ceiling <= 1,200 ft AND visibility <= 3 mi)
  day-core     comfortably inside sunrise/sunset (90 min edges)
  night-core   comfortably outside them (30 min twilight grace)
  edge rules   inside the edge windows, a dark sky (ceiling
               <= 2,500 ft) picks night; before sunrise and after
               sunset pick night; otherwise day.

Weather may only move the theme when it is FRESH: the context
block serves its last good cache marked stale when a refresh
fails, potentially for days, so a stale storm reading must not
force the night theme at midday indefinitely. Stale or hour-old
weather disables the weather rules; the sun rules still apply.

Basemap grading: the estate bakes basemap_day.png /
basemap_night.png from the stock tiles ahead of time
(grade_basemaps). grade_basemap() here does the same grades at
runtime with Pillow only, so a caller can grade the surface's
cached basemap per theme and cache the result per theme (the
player does). Night is a luminance-driven navy ramp (water
darkest, land a step lighter, roads/labels pale) with hue-class
tints; day is a gentle paper-light grade so the stock tiles sit
under bright-glass panels as one designed surface.
"""
import math
import os
from datetime import datetime, timedelta, timezone

from PIL import Image, ImageChops

from render.palette import map_color, palette

# Theme decision thresholds (named, on purpose: the rule must
# stay explainable from the frame log alone).
DARK_CEIL_FT = 2500    # BKN/OVC ceiling at or below this = a dark sky
STORM_CEIL_FT = 1200   # with visibility at or below STORM_VIS_MI, a
STORM_VIS_MI = 3.0     # genuinely dark storm: night theme even midday
EDGE_IN_MIN = 90       # inside sunrise/sunset, weather may move the switch
EDGE_OUT_MIN = 30      # outside them, twilight grace before night is firm

# The day scheme: light glass, dark ink. Keys mirror
# render/palette.py's scheme so renderers ask for the same names
# under either theme. The night scheme IS palette.py's designed
# scheme, so only panel colours are added for it.
_DAY = {
    "bg": (238, 242, 246),
    "land": (226, 230, 234),
    "water": (196, 216, 234),
    "text": (17, 27, 41),
    "dim": (82, 100, 120),
    "accent": (198, 104, 0),
    "arrival": (0, 112, 172),
    "departure": (18, 132, 62),
    "other": (108, 114, 126),
    "stale": (140, 148, 158),
    "alert_bg": (166, 32, 32),
    "alert_text": (255, 255, 255),
    "rail": (198, 90, 20),
    "chip_bg": (247, 250, 252),
    "chip_border": (110, 130, 152),
    "vessel": (42, 102, 158),
}

_PANEL = {
    "night": {
        "panel_bg": (10, 17, 28),
        "panel_edge": (148, 182, 214),
        "panel_text": (238, 244, 250),
        "panel_sub": (168, 188, 208),
        "panel_accent": (150, 205, 235),
        "panel_warn": (255, 190, 90),
    },
    "day": {
        "panel_bg": (247, 250, 252),
        "panel_edge": (110, 130, 152),
        "panel_text": (17, 27, 41),
        "panel_sub": (82, 100, 120),
        "panel_accent": (16, 92, 148),
        "panel_warn": (172, 106, 0),
    },
}

THEME_NAMES = ("day", "night")


def themed_palette(surface, theme):
    """palette(surface) with the theme applied.

    theme None or "night" returns the designed scheme (plus the
    night panel colours). "day" swaps in the light scheme on
    full-colour surfaces; on mono/e-ink surfaces the surface's
    own colour mode still governs the base scheme and only the
    panel colours follow the theme, passed through map_color so
    the mode's mapping stays honest."""
    pal = dict(palette(surface))
    name = theme if theme in THEME_NAMES else "night"
    if name == "day" and getattr(surface, "color", "full") == "full":
        pal.update(_DAY)
    for k, rgb in _PANEL[name].items():
        pal[k] = map_color(rgb, surface)
    return pal


def sun_times(day, lat, lon, tz_name="UTC"):
    """(sunrise, sunset) as aware datetimes in tz_name for a date,
    via the standard NOAA solar approximation. Stdlib only, no
    network. Returns (None, None) in polar day/night."""
    try:
        from zoneinfo import ZoneInfo
        tz = ZoneInfo(tz_name)
    except Exception:
        tz = timezone.utc
    n = day.timetuple().tm_yday
    lng_hour = lon / 15.0

    def calc(is_sunrise):
        t = n + ((6.0 if is_sunrise else 18.0) - lng_hour) / 24.0
        m = (0.9856 * t) - 3.289
        lng = (m + 1.916 * math.sin(math.radians(m))
               + 0.020 * math.sin(math.radians(2 * m)) + 282.634) % 360.0
        ra = math.degrees(math.atan(
            0.91764 * math.tan(math.radians(lng)))) % 360.0
        ra += (math.floor(lng / 90.0) * 90.0
               - math.floor(ra / 90.0) * 90.0)
        ra /= 15.0
        sin_dec = 0.39782 * math.sin(math.radians(lng))
        cos_dec = math.cos(math.asin(sin_dec))
        cos_h = ((math.cos(math.radians(90.833))
                  - sin_dec * math.sin(math.radians(lat)))
                 / (cos_dec * math.cos(math.radians(lat))))
        if cos_h > 1.0 or cos_h < -1.0:
            return None
        h = ((360.0 - math.degrees(math.acos(cos_h))) if is_sunrise
             else math.degrees(math.acos(cos_h)))
        h /= 15.0
        tt = h + ra - 0.06571 * t - 6.622
        return (tt - lng_hour) % 24.0

    sr_h, ss_h = calc(True), calc(False)
    if sr_h is None or ss_h is None:
        return None, None
    base = datetime(day.year, day.month, day.day, tzinfo=timezone.utc)
    sr = (base + timedelta(hours=sr_h)).astimezone(tz)
    ss = (base + timedelta(hours=ss_h)).astimezone(tz)
    # The NOAA UT result wraps at 24h: a summer sunset in the
    # western hemisphere lands in the small hours of the next UTC
    # day, which is still the same local evening. Normalise both
    # onto the local date.
    while sr.date() < day:
        sr += timedelta(days=1)
    while sr.date() > day:
        sr -= timedelta(days=1)
    while ss.date() < day:
        ss += timedelta(days=1)
    while ss.date() > day:
        ss -= timedelta(days=1)
    return sr, ss


def decide_theme(context, now=None, lat=0.0, lon=0.0, tz_name="UTC",
                 override=None):
    """Pick "day" or "night" for this frame; returns (name, why)
    where why names every input, so a wrong theme is diagnosable
    from the log.

    context is the state's context object (flights/context.py's
    build_context shape); now is an aware datetime in tz_name
    (default: now in tz_name). override "day"/"night" (the
    display.theme config value, or an environment override the
    caller resolves) always wins."""
    ov = (override if override is not None
          else os.environ.get("OVERHEAD_THEME", "auto"))
    ov = str(ov).strip().lower()
    if ov in THEME_NAMES:
        return ov, "override theme=%s" % ov
    try:
        from zoneinfo import ZoneInfo
        tz = ZoneInfo(tz_name)
    except Exception:
        tz = timezone.utc
    now = now or datetime.now(tz)
    if now.tzinfo is None:
        now = now.replace(tzinfo=tz)
    sr, ss = sun_times(now.date(), lat, lon, tz_name)
    wblock = ((context or {}).get("weather") or {})
    metar = wblock.get("metar") or {}
    # Weather may only move the theme when it is FRESH (see the
    # module docstring): stale or hour-old weather disables the
    # weather rules; the sun rules still apply.
    wx_fresh = not wblock.get("stale")
    fa = wblock.get("fetched_at")
    if wx_fresh and isinstance(fa, (int, float)):
        wx_fresh = (now.timestamp() - fa) <= 3600
    ceil_ft = metar.get("ceiling_ft") if wx_fresh else None
    vis = metar.get("visibility_mi") if wx_fresh else None
    base = ("sunrise %s sunset %s now %s ceil_ft %s vis_mi %s "
            "wx_fresh %s"
            % (sr.strftime("%H:%M") if sr else "--:--",
               ss.strftime("%H:%M") if ss else "--:--",
               now.strftime("%H:%M"), ceil_ft, vis, wx_fresh))
    if sr is None or ss is None:
        return "night", base + " rule=no-sun-times-fallback"
    dark_sky = ceil_ft is not None and ceil_ft <= DARK_CEIL_FT
    storm = (dark_sky and ceil_ft <= STORM_CEIL_FT
             and vis is not None and vis <= STORM_VIS_MI)
    if sr <= now <= ss and storm:
        return "night", base + " rule=storm-dark"
    if sr + timedelta(minutes=EDGE_IN_MIN) <= now \
            <= ss - timedelta(minutes=EDGE_IN_MIN):
        return "day", base + " rule=day-core"
    if (now < sr - timedelta(minutes=EDGE_OUT_MIN)
            or now > ss + timedelta(minutes=EDGE_OUT_MIN)):
        return "night", base + " rule=night-core"
    if dark_sky:
        return "night", base + " rule=edge-dark-sky"
    if now < sr:
        return "night", base + " rule=edge-before-sunrise"
    if now > ss:
        return "night", base + " rule=edge-after-sunset"
    return "day", base + " rule=edge-clear"


# --- basemap grading -------------------------------------------------

_NIGHT_STOPS = (0.0, 0.60, 0.80, 0.90, 1.0)
_NIGHT_COLS = ((5, 9, 18), (13, 21, 37), (21, 33, 55),
               (33, 48, 74), (104, 132, 172))


def _ramp_lut(channel):
    """A 256-entry LUT mapping luminance through the night ramp
    for one channel."""
    lut = []
    for v in range(256):
        x = v / 255.0
        for i in range(len(_NIGHT_STOPS) - 1):
            lo, hi = _NIGHT_STOPS[i], _NIGHT_STOPS[i + 1]
            if x <= hi or i == len(_NIGHT_STOPS) - 2:
                frac = 0.0 if hi == lo else (x - lo) / (hi - lo)
                c = (_NIGHT_COLS[i][channel]
                     + frac * (_NIGHT_COLS[i + 1][channel]
                               - _NIGHT_COLS[i][channel]))
                lut.append(max(0, min(255, int(round(c)))))
                break
    return lut


def _grade_night(img):
    src = img.convert("RGB")
    lum = src.convert("L")
    ramp = Image.merge("RGB", tuple(
        lum.point(_ramp_lut(c)) for c in range(3)))
    # Hue-class tints: blue-dominant pixels pushed deeper blue
    # (water), green-dominant pushed teal (vegetation).
    r, g, b = src.split()
    water = ImageChops.subtract(b, r).point(
        lambda v: 255 if v > 8 else 0)
    green = ImageChops.subtract(g, b).point(
        lambda v: 255 if v > 5 else 0)
    water_tint = Image.merge("RGB", (
        ramp.split()[0].point(lambda v: int(v * 0.60)),
        ramp.split()[1].point(lambda v: int(v * 0.78)),
        ramp.split()[2].point(lambda v: min(255, int(v * 1.22)))))
    green_tint = Image.merge("RGB", (
        ramp.split()[0].point(lambda v: int(v * 0.72)),
        ramp.split()[1].point(lambda v: min(255, int(v * 1.10))),
        ramp.split()[2].point(lambda v: int(v * 0.94))))
    out = Image.composite(water_tint, ramp, water)
    out = Image.composite(green_tint, out, green)
    return out


def _grade_day(img):
    src = img.convert("RGB")
    lum = src.convert("L").convert("RGB")
    out = Image.blend(src, lum, 0.08)
    return out.point(lambda v: max(0, min(255, int(v * 1.03 + 3))))


def grade_basemap(img, theme):
    """The basemap graded for a theme. Returns a new image; the
    input is never mutated. theme None returns a plain copy."""
    if theme == "night":
        return _grade_night(img)
    if theme == "day":
        return _grade_day(img)
    return img.convert("RGB").copy()
