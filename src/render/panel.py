#!/usr/bin/env python3
"""panel.py - the sky info panel: a spotlight card over the map.

Ported from the estate Forum renderer (Dec 2026), where the panel
shipped first at the panel's native 1920x1080; see
docs/narrative/2026-12-15-info-panel-hires-themes-port.md.

The panel sits at the map's top right and shows ONE thing:

  - the spotlight entry, when a cool aircraft is being featured
    (flights/blurbs.py's rotation): tail + type title, the type
    description, the operator line, the grounded blurb, and the
    stat line, with the carrier logo and the aircraft-type icon
    as two large tiles at the panel's top right - or
  - the sky context block (weather, derived runway flow, NAS
    status, NWS alerts from flights/blurbs.py's context_lines)
    when nothing is cool enough to feature.

Sizes are authored at the 1080-line native reference and scaled
by the surface's height, so a 1920x1080 surface gets the panel at
its native size - never an upscaled smaller render (the hi-res
rule; see the narrative doc). Below 1100x550 the panel does not
draw at all: on a small surface it crowds out the map it is
supposed to annotate, which is why the estate's 1024x600 panel
deliberately never shipped one. A surface opts in with the
"info-panel" layer; render/sky_map.py reserves the panel's rect
with the chip placer so labels never slide under it.

Icons follow render/type_icons.py's precedence (a builder-
supplied carrier logo, else the type silhouette) and degrade to
no tile when absent: decoration never blocks data.
"""
from PIL import Image, ImageDraw

from render import fonts, type_icons

REF_H = 1080.0          # the native reference height sizes author at
PANEL_W = 620           # panel width at the reference height
MARGIN = 18             # frame margin at the reference height
LOGO_BOX = 70           # carrier tile at the reference height
ICON_BOX = 96           # type-icon tile at the reference height
MIN_W, MIN_H = 1100, 550


def _s(surface):
    return surface.height / REF_H


def panel_available(surface):
    """True when the surface is big enough to carry the panel."""
    return surface.width >= MIN_W and surface.height >= MIN_H


def panel_reserve(surface):
    """The rect (x, y, w, h) renderers reserve for the panel:
    worst-case height, so chips placed before the panel draws
    still never slide under it. None when unavailable."""
    if not panel_available(surface):
        return None
    s = _s(surface)
    w = int(round(PANEL_W * s))
    h = min(int(round(360 * s)), surface.height // 2)
    x = surface.width - w - int(round(MARGIN * s))
    y = int(round(MARGIN * s))
    return (x, y, w, h)


def _wrap(text, size, maxw, bold=False):
    out, cur = [], ""
    for word in (text or "").split():
        trial = (cur + " " + word).strip()
        if fonts.measure(trial, size, bold=bold)[0] <= maxw or not cur:
            cur = trial
        else:
            out.append(cur)
            cur = word
    if cur:
        out.append(cur)
    return out


def _tidy_type_desc(desc):
    return " ".join(
        w.title() if (w.isalpha() and w.isupper() and len(w) >= 4) else w
        for w in (desc or "").split())


def _tile(img, draw, x, y, box, radius, edge):
    draw.rounded_rectangle([x, y, x + box, y + box], radius=radius,
                           fill=(255, 255, 255, 255))
    draw.rounded_rectangle([x, y, x + box, y + box], radius=radius,
                           outline=edge + (255,), width=1)


def draw_info_panel(img, surface, pal, entry, context,
                    airport_label=None, logos_dir=None):
    """Draw the panel onto img (modified in place). entry is a
    blurbs payload entry ({"dossier", "blurb", "stat_line"}) or
    None; context is blurbs.context_lines() output for the
    fallback. Returns the drawn rect (x, y, w, h), or None when
    the surface is too small or there is nothing to show."""
    if not panel_available(surface):
        return None
    if entry is None and not context:
        return None
    s = _s(surface)
    w = int(round(PANEL_W * s))
    x0 = surface.width - w - int(round(MARGIN * s))
    y0 = int(round(MARGIN * s))
    pad = int(round(24 * s))
    bg = pal["panel_bg"] + (232,)
    edge = pal["panel_edge"]
    text_col = pal["panel_text"] + (255,)
    sub_col = pal["panel_sub"] + (255,)

    ov = Image.new("RGBA", img.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(ov)
    radius = max(4, int(round(12 * s)))

    if entry is not None:
        d = entry["dossier"]
        f_title = surface.font_floor(int(round(32 * s)))
        f_sub = surface.font_floor(int(round(22 * s)))
        f_body = surface.font_floor(int(round(24 * s)))
        f_stat = surface.font_floor(int(round(20 * s)))
        title = (d.get("tail") or d.get("callsign") or "?") + (
            " · " + d["type"] if d.get("type") else "")
        sub = _tidy_type_desc(d.get("type_desc")
                              or d.get("registry_mfr_model") or "")
        op_line = ""
        if d.get("operator_display"):
            op_line = d["operator_display"] + (
                (" · " + d["operator_role"])
                if d.get("operator_role") else "")
        elif d.get("individual"):
            op_line = "PRIVATELY FLOWN"
        tiles_w = int(round((LOGO_BOX + ICON_BOX + 28) * s))
        textw = w - pad * 2 - tiles_w
        body_lines = _wrap(entry["blurb"], f_body, w - pad * 2)
        stat_lines = _wrap(entry["stat_line"], f_stat, w - pad * 2)
        gap = int(round(9 * s))
        ph = (pad + f_title + int(round(6 * s)) + f_sub
              + int(round(6 * s)) + f_sub + int(round(12 * s))
              + len(body_lines) * (f_body + gap) + int(round(10 * s))
              + len(stat_lines) * (f_stat + int(round(4 * s)))
              + pad - int(round(12 * s)))
        draw.rounded_rectangle([x0, y0, x0 + w, y0 + ph],
                               radius=radius, fill=bg,
                               outline=edge + (255,), width=2)
        cy = y0 + pad
        draw.text((x0 + pad, cy), title,
                  font=fonts.get_font(f_title, bold=True), fill=text_col)
        # both tiles, large, at the panel's top right: the type
        # icon first (rightmost), then the carrier logo
        logo = type_icons.carrier_logo(
            d.get("callsign"), logos_dir=logos_dir,
            size_px=int(round(ICON_BOX * s)))
        icon = type_icons.type_icon(
            d.get("type"), helicopter=bool(d.get("is_helicopter")),
            size_px=int(round(ICON_BOX * s)))
        txr = x0 + w - pad
        for tile_img, box_ref, kind in (
                (icon, ICON_BOX, "type"), (logo, LOGO_BOX, "logo")):
            if tile_img is None:
                continue
            box = int(round(box_ref * s))
            txr -= box
            _tile(ov, draw, txr, cy, box, max(3, int(round(6 * s))),
                  pal["chip_border"])
            tile = tile_img.resize((box, box), Image.LANCZOS)
            if kind == "type":
                # The silhouette's shape lives in its alpha; the
                # tile is white under both themes (it is a light
                # card for marks, like the estate panel's), so the
                # tint is a fixed dark ink, not the theme's text
                # colour - near-white at night would wash out.
                ink = Image.new("RGBA", (box, box), (24, 32, 44, 255))
                ov.paste(ink, (txr, cy), tile)
            else:
                ov.paste(tile, (txr, cy), tile)
            txr -= int(round(10 * s))
        cy += f_title + int(round(6 * s))
        if sub:
            while fonts.measure(sub, f_sub)[0] > textw and len(sub) > 4:
                sub = sub[:-2]
            draw.text((x0 + pad, cy), sub,
                      font=fonts.get_font(f_sub), fill=text_col)
        cy += f_sub + int(round(6 * s))
        if op_line:
            draw.text((x0 + pad, cy), op_line,
                      font=fonts.get_font(f_sub),
                      fill=pal["panel_accent"] + (255,))
        cy += f_sub + int(round(12 * s))
        for ln in body_lines:
            draw.text((x0 + pad, cy), ln,
                      font=fonts.get_font(f_body), fill=text_col)
            cy += f_body + gap
        cy += int(round(1 * s))
        for ln in stat_lines:
            draw.text((x0 + pad, cy), ln,
                      font=fonts.get_font(f_stat, bold=True),
                      fill=sub_col)
            cy += f_stat + int(round(4 * s))
        rect = (x0, y0, w, ph)
    else:
        f_title = surface.font_floor(int(round(30 * s)))
        f_body = surface.font_floor(int(round(22 * s)))
        body = []
        for ln in context:
            body.extend(_wrap(ln, f_body, w - int(round(48 * s))))
        ph = (int(round(24 * s)) + f_title + int(round(12 * s))
              + len(body) * (f_body + int(round(10 * s)))
              + int(round(18 * s)))
        draw.rounded_rectangle([x0, y0, x0 + w, y0 + ph],
                               radius=radius, fill=bg,
                               outline=edge + (255,), width=2)
        cy = y0 + int(round(24 * s))
        label = airport_label or "HOME AIRPORT"
        draw.text((x0 + int(round(24 * s)), cy),
                  "SKY CONTEXT · %s" % label,
                  font=fonts.get_font(f_title, bold=True), fill=text_col)
        cy += f_title + int(round(12 * s))
        for ln in body:
            col = pal["panel_warn"] if ln.startswith("NWS:") \
                else pal["panel_text"]
            draw.text((x0 + int(round(24 * s)), cy), ln,
                      font=fonts.get_font(f_body), fill=col + (255,))
            cy += f_body + int(round(10 * s))
        rect = (x0, y0, w, ph)

    img.paste(Image.alpha_composite(img.convert("RGBA"), ov).convert("RGB"),
              (0, 0))
    return rect
