#!/usr/bin/env python3
"""type_icons.py - the small picture in an aircraft chip.

A chip can carry one square icon at its right edge. Two kinds of
icon exist, and the precedence is deliberate:

  1. A carrier logo, when the builder has supplied one. The kit
     ships NO airline logos: they are the carriers' trademarks,
     and a home display has no business redistributing them. If
     you have marks you are entitled to use, put one PNG per
     carrier in a logos directory, named by the carrier's
     3-letter ICAO code (e.g. "ASA.png"), and point
     display.logos_dir at it. carrier_logo() finds them by the
     callsign's prefix only: the registered owner in the feed is
     often a leasing trust, never the operating carrier, and a
     registration-style callsign has no carrier at all.

  2. An aircraft-type silhouette, from the set that DOES ship
     with the kit (src/render/type-icons/: eleven category PNGs
     plus type_icons.json mapping ICAO type designators to
     categories). The shipped PNGs are dark silhouettes on
     white; type_icon() converts them to a white silhouette
     whose alpha channel is the shape, so a renderer can tint
     the shape with its own ink colour and drop it on any chip
     background, dark or light. A helicopter is recognised by
     the caller (the type classification in
     flights/aircraft_types.py), not guessed here; an unlisted
     designator falls back by class via the JSON's fallback
     block.

chip_icon() is the one call a renderer makes: it returns
(image, kind) with kind "logo" or "type", or (None, None).
Anything missing (no logos dir, no JSON, no PNG, Pillow absent)
returns (None, None), and the chip renders exactly as it did
before icons existed: text only. Icons are decoration over
honest data, and their absence is never an error.
"""
import json
import os

DEFAULT_ICONS_DIR = os.path.join(os.path.dirname(
    os.path.abspath(__file__)), "type-icons")
DEFAULT_ICON_PX = 28

_logo_cache = {}
_icon_maps = {}           # icons_dir -> (designator map, fallback)
_icon_cache = {}


def _load_icon_map(icons_dir):
    """Load type_icons.json from icons_dir. Returns (map,
    fallback); a missing or unreadable file yields empty dicts,
    so type_icon() falls back by class and then to None."""
    try:
        with open(os.path.join(icons_dir, "type_icons.json")) as f:
            spec = json.load(f)
    except Exception:
        return {}, {}
    mapping = {}
    for cat, codes in (spec.get("categories") or {}).items():
        for code in codes or []:
            mapping[str(code).strip().upper()] = cat
    return mapping, (spec.get("fallback") or {})


def category_for(type_code, helicopter=False, icons_dir=None):
    """The silhouette category for an ICAO type designator, or
    None when no mapping file is available. Unlisted designators
    fall back by class (helicopter vs fixed-wing)."""
    global _icon_maps
    icons_dir = icons_dir or DEFAULT_ICONS_DIR
    if icons_dir not in _icon_maps:
        _icon_maps[icons_dir] = _load_icon_map(icons_dir)
    mapping, fallback = _icon_maps[icons_dir]
    if not mapping:
        return None
    t = str(type_code or "").strip().upper()
    cat = mapping.get(t)
    if cat is None:
        cat = fallback.get(
            "helicopter" if helicopter else "fixed_wing",
            "ga-lowwing")
    return cat


def _load_logo(path, size_px):
    try:
        from PIL import Image
        raw = Image.open(path)
        return raw.convert("RGBA").resize((size_px, size_px),
                                           Image.LANCZOS)
    except Exception:
        return None


def _load_silhouette(path, size_px):
    """A shipped category PNG -> a white RGBA image whose alpha
    is the silhouette shape (source luminance inverted: the dark
    shape opaque, the white ground transparent)."""
    try:
        from PIL import Image
        raw = Image.open(path).convert("L").resize(
            (size_px, size_px), Image.LANCZOS)
        alpha = raw.point(lambda v: 255 - v)
        _lo, hi = alpha.getextrema()
        if 0 < hi < 255:
            # The source silhouettes are near-black, not pure
            # black; stretch so the darkest shape pixel is fully
            # opaque and the edges keep their softness.
            alpha = alpha.point(lambda v: int(v * 255 / hi))
        img = Image.new("RGBA", (size_px, size_px),
                        (255, 255, 255, 0))
        img.putalpha(alpha)
        return img
    except Exception:
        return None


def type_icon(type_code, helicopter=False, size_px=DEFAULT_ICON_PX,
              icons_dir=None):
    """Category silhouette for a type designator: a white PIL
    image with the shape in its alpha channel, or None when
    unavailable. Tint it with your ink colour when pasting (see
    render/sky_map.py)."""
    icons_dir = icons_dir or DEFAULT_ICONS_DIR
    cat = category_for(type_code, helicopter, icons_dir)
    if cat is None:
        return None
    key = (icons_dir, cat, size_px)
    if key not in _icon_cache:
        _icon_cache[key] = _load_silhouette(
            os.path.join(icons_dir, cat + ".png"), size_px)
    return _icon_cache[key]


def carrier_logo(callsign, logos_dir=None, size_px=DEFAULT_ICON_PX):
    """A builder-supplied carrier mark for a callsign, or None.

    Keyed on the 3-letter ICAO callsign prefix only, and only
    for callsigns shaped like an airline flight (prefix plus a
    digit): "ASA123" can have a carrier; "N123AB" cannot.
    logos_dir None (the default) means no logos are configured,
    so this always returns None out of the box.
    """
    if not logos_dir or not callsign:
        return None
    cs = str(callsign).strip().upper()
    if len(cs) < 4 or not cs[:3].isalpha() or not cs[3].isdigit():
        return None
    code = cs[:3]
    key = (logos_dir, code, size_px)
    if key not in _logo_cache:
        _logo_cache[key] = _load_logo(
            os.path.join(logos_dir, code + ".png"), size_px)
    return _logo_cache[key]


def chip_icon(callsign, type_code, helicopter=False, logos_dir=None,
              icons_dir=None, size_px=DEFAULT_ICON_PX):
    """The one icon a chip shows, as (image, kind): a carrier
    logo when the builder supplied one for the carrier (kind
    "logo"), else the type silhouette (kind "type"), else
    (None, None) for a text-only chip."""
    logo = carrier_logo(callsign, logos_dir, size_px)
    if logo is not None:
        return logo, "logo"
    icon = type_icon(type_code, helicopter, size_px, icons_dir)
    if icon is not None:
        return icon, "type"
    return None, None
