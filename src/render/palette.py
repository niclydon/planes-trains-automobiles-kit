#!/usr/bin/env python3
"""palette.py - colour per surface colour mode.

One data layer feeds very different glass: a full-colour panel,
a blue monochrome LED matrix, a plain monochrome display, an
e-ink panel. Renderers never hard-code an RGB value; they ask
this module for a named colour and get the right value for the
surface's mode.

Modes:
  full      - the colours as designed (a dark, map-friendly scheme).
  mono-blue - every colour mapped onto a single-hue blue ramp by
              luminance, the way a blue LED matrix or a blue-backlit
              LCD can only ever show brightness in one hue.
  mono      - every colour mapped to its luminance grey.
  eink-grey - a light scheme (white background, dark ink) with
              every colour quantised to four grey levels, which is
              all most e-ink panels reproduce honestly.
"""


def _luminance(rgb):
    r, g, b = rgb
    return int(round(0.299 * r + 0.587 * g + 0.114 * b))


# The designed scheme for a full-colour surface: dark background
# so a wall display does not light up the room, green for
# arrivals, blue for departures, amber for accents and alerts.
_FULL = {
    "bg": (14, 18, 24),
    "land": (30, 38, 46),
    "water": (16, 34, 54),
    "text": (236, 241, 246),
    "dim": (138, 150, 163),
    "accent": (255, 196, 0),
    "arrival": (84, 204, 122),
    "departure": (92, 164, 255),
    "other": (205, 210, 216),
    "stale": (110, 118, 128),
    "alert_bg": (166, 32, 32),
    "alert_text": (255, 255, 255),
    "rail": (255, 142, 60),
    "chip_bg": (8, 11, 15),
    "chip_border": (90, 102, 116),
    "vessel": (120, 220, 230),
}

# The e-ink scheme starts light: white paper, near-black ink.
# map_color quantises these to four levels, so the relationships
# (alert darkest band, dim text a step lighter) survive.
_EINK = {
    "bg": (255, 255, 255),
    "land": (238, 238, 238),
    "water": (210, 210, 210),
    "text": (0, 0, 0),
    "dim": (110, 110, 110),
    "accent": (60, 60, 60),
    "arrival": (40, 40, 40),
    "departure": (90, 90, 90),
    "other": (70, 70, 70),
    "stale": (160, 160, 160),
    "alert_bg": (0, 0, 0),
    "alert_text": (255, 255, 255),
    "rail": (80, 80, 80),
    "chip_bg": (255, 255, 255),
    "chip_border": (90, 90, 90),
    "vessel": (100, 100, 100),
}

_EINK_LEVELS = (0, 85, 170, 255)


def map_color(rgb, surface):
    """Apply the surface's colour mode to one RGB tuple."""
    mode = getattr(surface, "color", "full") if surface is not None \
        else "full"
    if mode == "full":
        return tuple(int(c) for c in rgb)
    lum = _luminance(rgb)
    if mode == "mono-blue":
        # One hue, brightness carried by luminance. The channel
        # ratios keep mid greys visibly blue rather than navy mud.
        return (int(lum * 0.18), int(lum * 0.48), int(lum))
    if mode == "mono":
        return (lum, lum, lum)
    if mode == "eink-grey":
        level = min(_EINK_LEVELS,
                    key=lambda lv: abs(lv - lum))
        return (level, level, level)
    return tuple(int(c) for c in rgb)


def palette(surface):
    """All named colours for a surface, already mode-mapped."""
    mode = getattr(surface, "color", "full") if surface is not None \
        else "full"
    base = _EINK if mode == "eink-grey" else _FULL
    return {name: map_color(rgb, surface) for name, rgb in base.items()}
