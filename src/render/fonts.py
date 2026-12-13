#!/usr/bin/env python3
"""fonts.py - one place that turns a pixel size into a font.

Renderers ask for fonts by size only; this module finds a real
TrueType face (DejaVu Sans ships with most Linux installs and is
the usual Pillow companion) and falls back to Pillow's built-in
bitmap font when no TrueType face is available. Sizes are cached:
rendering a frame asks for the same few sizes many times.

Callers are expected to pass sizes already passed through
Surface.font_floor, so nothing here ever shrinks text below a
surface's minimum type size.
"""
import os

from PIL import ImageFont

_CACHE = {}

# Candidate TrueType paths, in preference order. The first path
# that exists wins; the list covers the common Linux locations
# plus a font bundled next to this package if a distributor
# chooses to ship one.
_REGULAR_CANDIDATES = (
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/TTF/DejaVuSans.ttf",
    "/usr/share/fonts/dejavu/DejaVuSans.ttf",
    os.path.join(os.path.dirname(os.path.abspath(__file__)),
                 "fonts", "DejaVuSans.ttf"),
)
_BOLD_CANDIDATES = (
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/TTF/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/dejavu/DejaVuSans-Bold.ttf",
    os.path.join(os.path.dirname(os.path.abspath(__file__)),
                 "fonts", "DejaVuSans-Bold.ttf"),
)


def _first_existing(paths):
    for p in paths:
        if os.path.exists(p):
            return p
    return None


def get_font(size, bold=False):
    """A font at exactly `size` pixels (never smaller).

    Falls back to Pillow's load_default(size), which on Pillow
    10 and later accepts a size and returns a scalable face when
    one is available to Pillow itself.
    """
    size = max(1, int(round(size)))
    key = (size, bool(bold))
    if key in _CACHE:
        return _CACHE[key]
    path = _first_existing(_BOLD_CANDIDATES if bold
                           else _REGULAR_CANDIDATES)
    font = None
    if path:
        try:
            font = ImageFont.truetype(path, size)
        except Exception:
            font = None
    if font is None:
        try:
            font = ImageFont.load_default(size)
        except TypeError:
            font = ImageFont.load_default()
    _CACHE[key] = font
    return font


def measure(text, size, bold=False):
    """(width_px, height_px) of `text` at `size`.

    Height is the face's full line height (ascent + descent), so
    stacked lines measured this way never overlap. The signature
    matches the measure(text, size) duck type common.chips wants.
    """
    font = get_font(size, bold=bold)
    try:
        left, _top, right, _bottom = font.getbbox(text)
        width = right - left
    except Exception:
        width = len(text) * max(1, int(size * 0.6))
    try:
        ascent, descent = font.getmetrics()
        height = ascent + descent
    except Exception:
        height = int(size * 1.25)
    return int(width), int(height)
