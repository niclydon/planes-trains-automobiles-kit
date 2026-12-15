#!/usr/bin/env python3
"""sky_map.py - draw the sky: aircraft over the cached basemap.

One state snapshot (flights/state.json shape) becomes one frame
per surface. The same moment renders differently on different
glass because the surface profile drives everything: which
layers draw, how many labels fit, how much each label says, and
the smallest type allowed.

Honesty rules drawn here:
  - Positions between fixes are dead reckoning along the fix's
    own heading and speed, capped by the sector config; nothing
    is ever invented beyond that glide.
  - A stale fix (older than fix_freshness_s) draws hollow and
    dim: the map shows that the position is old.
  - A down feed draws a FEED DOWN band over the basemap. The
    alternative, a frozen pretty map, would be a lie.
  - A chip's second line is the route when one was resolved,
    else the operator identity enrichment found, else the
    altitude/distance line. An unresolved route is never
    papered over with a schedule guess (see flights/routes.py).
  - A chip may carry one icon (render/type_icons.py): a
    builder-supplied carrier logo, else the aircraft-type
    silhouette. Missing icon files degrade to the text chip,
    silently; decoration never blocks data.
"""
import math
import os
import sys
import time

from PIL import Image, ImageDraw

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from common import geo  # noqa: E402
from common.chips import ChipPlacer, chip_size  # noqa: E402
from common.config import home_latlon, sector_cfg  # noqa: E402
from render import fonts  # noqa: E402
from render import panel as panel_mod  # noqa: E402
from render import type_icons  # noqa: E402
from render.matrix import display_code  # noqa: E402
from render.palette import palette  # noqa: E402
from render.themes import themed_palette  # noqa: E402

KT_TO_KMH = 1.852


def _scale(surface):
    """Frame scale relative to the 600 px reference height."""
    return min(surface.width, surface.height) / 600.0


def _icon_cap(scale):
    """Largest chip icon tile (px) at this frame scale.

    Hi-res rule: sizes author against the 600 px reference
    height and scale with the frame, so a native 1920x1080 frame
    gets proportionally larger tiles (79 px at scale 1.8) instead
    of the reference-size tile upscaled by the display. The cap
    stays under the shipped type icons' 140 px native size, so a
    tile is never upscaled past its source art."""
    return min(96, max(44, int(round(44 * scale))))


def _sector(state, cfg):
    sec = sector_cfg(cfg)
    for k, v in ((state or {}).get("sector") or {}).items():
        if v is not None:
            sec[k] = v
    return sec


def _display_pos(ac, generated_at, sec):
    """Where to draw an aircraft: its fix, glided by dead reckoning.

    Returns (lat, lon, age_s). The glide never exceeds
    dead_reckon_max_age_s and never uses anything but the fix's
    own heading and ground speed.
    """
    age = generated_at - float(ac.get("fix_time") or generated_at)
    if age < 0:
        age = 0.0
    glide = min(age, float(sec.get("dead_reckon_max_age_s", 120)))
    lat, lon = float(ac["lat"]), float(ac["lon"])
    heading = ac.get("heading_deg")
    speed = ac.get("ground_speed_kt")
    if heading is not None and speed:
        dist_km = float(speed) * KT_TO_KMH * glide / 3600.0
        if dist_km > 0:
            lat, lon = geo.destination_point(lat, lon,
                                             float(heading), dist_km)
    return lat, lon, age


def _relation_color(ac, home_airport, pal):
    if not home_airport:
        return pal["other"]
    route = ac.get("route") or {}
    target = str(home_airport).upper()

    def matches(airport):
        if not airport:
            return False
        codes = {str(airport.get("icao") or "").upper(),
                 str(airport.get("iata") or "").upper(),
                 display_code(airport)}
        return target in codes or display_code({"icao": target}) in codes

    if matches(route.get("dest")):
        return pal["arrival"]
    if matches(route.get("origin")):
        return pal["departure"]
    return pal["other"]


# Plane silhouette in (right, forward) units, nose at +11.
_PLANE = [(0, 11), (2.2, 3), (8, -0.5), (8, -3.5), (2, -1.8),
          (1.2, -6.5), (3.4, -6.5), (3.4, -8.5), (-3.4, -8.5),
          (-3.4, -6.5), (-1.2, -6.5), (-2, -1.8), (-8, -3.5),
          (-8, -0.5), (-2.2, 3)]


def _draw_plane(draw, x, y, heading_deg, size, fill, outline=None):
    h = math.radians(float(heading_deg or 0.0))
    fwd = (math.sin(h), -math.cos(h))
    right = (math.cos(h), math.sin(h))
    k = size / 11.0
    pts = [(x + (lx * right[0] + ly * fwd[0]) * k,
            y + (lx * right[1] + ly * fwd[1]) * k)
           for lx, ly in _PLANE]
    if fill is not None:
        draw.polygon(pts, fill=fill)
    if outline is not None:
        draw.polygon(pts, outline=outline)


def _draw_helicopter(draw, x, y, size, color, stale, surface):
    r = max(6.0, size)
    box = [x - r, y - r, x + r, y + r]
    if stale:
        draw.ellipse(box, outline=color, width=1)
    else:
        draw.ellipse(box, outline=color, width=2)
    size_px = surface.font_floor(int(round(r * 1.1)))
    font = fonts.get_font(size_px, bold=True)
    try:
        draw.text((x, y), "H", font=font, fill=color, anchor="mm")
    except Exception:
        tw, th = fonts.measure("H", size_px, bold=True)
        draw.text((x - tw / 2, y - th / 2), "H", font=font, fill=color)


def _chip_lines(ac, chip_lines):
    """The text lines a chip shows, per the surface's density."""
    callsign = str(ac.get("callsign") or ac.get("hex") or "?")
    type_code = str(ac.get("type_code") or "")
    line1 = (callsign + " " + type_code).strip()
    if chip_lines <= 0:
        return []
    if chip_lines == 1:
        return [line1]
    route = ac.get("route") or {}
    org = display_code(route.get("origin"))
    dst = display_code(route.get("dest"))
    route_line = ("%s>%s" % (org, dst)) if org and dst else None
    # No route: the operator identity enrichment resolved, when
    # it did, outranks the numbers line. "AIRLINE (ROLE)" reads
    # as a name, which is what this line is for.
    op_line = None
    if ac.get("operator_display"):
        op_line = str(ac["operator_display"])
        if ac.get("operator_role"):
            op_line += " (%s)" % ac["operator_role"]
    alt = ac.get("altitude_ft")
    dist = ac.get("dist_km")
    alt_line = None
    if alt is not None and dist is not None:
        alt_line = "%s ft · %.1f km" % (format(int(alt), ","), dist)
    elif alt is not None:
        alt_line = "%s ft" % format(int(alt), ",")
    elif dist is not None:
        alt_line = "%.1f km" % dist
    lines = [line1]
    if chip_lines >= 2:
        lines.append(route_line or op_line or alt_line)
    if chip_lines >= 3:
        lines.append(alt_line if (route_line or op_line) else None)
    return [ln for ln in lines if ln]


def _load_rail_geometry(cfg):
    """Best-effort rail geometry from the data dir (sky overlay)."""
    import json
    try:
        from render.basemap import data_dir
        path = os.path.join(data_dir(cfg), "rail_geometry.json")
        with open(path) as f:
            return json.load(f)
    except Exception:
        return None


def render_sky(state, cfg, surface, basemap_img, projector,
               rail_geometry=None, theme=None, panel=None):
    """One sky frame at exactly the surface's size.

    theme ("day"/"night", render/themes.py) swaps the palette;
    the basemap grading that goes with it is the caller's job
    (themes.grade_basemap, cached per theme by the player).
    panel, when given on a surface carrying the "info-panel"
    layer, is {"entry": a blurbs payload entry or None,
    "context": blurbs.context_lines() output, "airport_label",
    "logos_dir"} and draws render/panel.py's info panel at the
    top right, reserved against chip placement."""
    pal = themed_palette(surface, theme) \
        if (theme is not None or panel is not None) else palette(surface)
    img = basemap_img.convert("RGB")
    if img.size != surface.size:
        img = img.resize(surface.size, Image.LANCZOS)
    img = img.copy()
    draw = ImageDraw.Draw(img, "RGBA")
    scale = _scale(surface)
    w, h = surface.size

    home = home_latlon(cfg)
    if (state or {}).get("home"):
        sh = state["home"]
        home = (float(sh.get("lat", home[0])),
                float(sh.get("lon", home[1])))
    sec = _sector(state, cfg)
    generated_at = float((state or {}).get("generated_at")
                         or time.time())
    hx, hy = surface.home_pixel(home, projector)
    mpp = geo.metres_per_pixel(home[0], projector.zoom)
    max_km = float(sec.get("max_distance_km", 30))

    # -- rail underlay ------------------------------------------------
    if surface.has_layer("rail"):
        geometry = rail_geometry
        if geometry is None:
            geometry = _load_rail_geometry(cfg)
        for route in (geometry or {}).get("routes", {}).values():
            for line in route.get("polylines", []):
                pts = [projector.project(lat, lon) for lat, lon in line]
                if len(pts) >= 2:
                    draw.line(pts, fill=pal["rail"], width=2)

    # -- finals (approach lines) --------------------------------------
    if surface.has_layer("finals"):
        finals = (cfg.get("airports") or {}).get("finals") or []
        fin_size = surface.font_floor(int(round(10 * scale)))
        fin_font = fonts.get_font(fin_size)
        for fin in finals:
            try:
                tlat, tlon = fin["threshold"]
                bearing = float(fin["bearing_deg"])
            except Exception:
                continue
            start = geo.destination_point(float(tlat), float(tlon),
                                          (bearing + 180.0) % 360.0,
                                          12.0)
            p0 = projector.project(start[0], start[1])
            p1 = projector.project(float(tlat), float(tlon))
            draw.line([p0, p1], fill=pal["dim"], width=1)
            draw.ellipse([p1[0] - 2, p1[1] - 2, p1[0] + 2, p1[1] + 2],
                         outline=pal["dim"])
            if fin.get("label"):
                draw.text((p0[0] + 3, p0[1] + 3), str(fin["label"]),
                          font=fin_font, fill=pal["dim"])

    # -- range rings and sector wedge ---------------------------------
    if surface.has_layer("rings"):
        ring_size = surface.font_floor(int(round(10 * scale)))
        ring_font = fonts.get_font(ring_size)
        for frac in (0.25, 0.5, 0.75, 1.0):
            d_km = max_km * frac
            r = d_km * 1000.0 / mpp
            draw.ellipse([hx - r, hy - r, hx + r, hy + r],
                         outline=pal["dim"], width=1)
            label = "%g km" % d_km
            ly = hy - r - ring_size - 2
            if ly > 2:
                tw, _ = fonts.measure(label, ring_size)
                draw.text((hx - tw / 2, ly), label, font=ring_font,
                          fill=pal["dim"])
        window = sec.get("bearing_deg") or [0, 360]
        lo, hi = float(window[0]), float(window[1])
        span = (hi - lo) % 360.0
        if 0 < span < 360.0:
            r = max_km * 1000.0 / mpp
            for b in (lo, hi):
                ex = hx + r * math.sin(math.radians(b))
                ey = hy - r * math.cos(math.radians(b))
                draw.line([(hx, hy), (ex, ey)], fill=pal["dim"],
                          width=1)
            start = (lo - 90.0) % 360.0
            end = start + span
            box = [hx - r, hy - r, hx + r, hy + r]
            if end <= 360.0:
                draw.arc(box, start=start, end=end, fill=pal["accent"],
                         width=1)
            else:
                draw.arc(box, start=start, end=360.0,
                         fill=pal["accent"], width=1)
                draw.arc(box, start=0.0, end=end - 360.0,
                         fill=pal["accent"], width=1)

    # -- vessels -------------------------------------------------------
    if surface.has_layer("vessels"):
        for v in (state or {}).get("vessels") or []:
            try:
                x, y = projector.project(float(v["lat"]),
                                         float(v["lon"]))
            except Exception:
                continue
            if not projector.in_frame(x, y, margin=10):
                continue
            r = max(4.0, 5.0 * scale)
            draw.polygon([(x, y - r), (x + r * 0.7, y), (x, y + r),
                          (x - r * 0.7, y)], fill=pal["vessel"])
            if surface.density == "full" and v.get("name"):
                vsize = surface.font_floor(int(round(9 * scale)))
                draw.text((x + r + 2, y - vsize / 2), str(v["name"]),
                          font=fonts.get_font(vsize), fill=pal["vessel"])

    # -- bands: sizes first, so chips can avoid them -------------------
    feed = (state or {}).get("feed_status") or {}
    feed_down = feed.get("ok") is False
    alerts = list((state or {}).get("alerts") or [])
    show_alert_band = bool(alerts) and surface.alerts == "map"
    band_size = surface.font_floor(int(round(15 * scale)))
    band_font = fonts.get_font(band_size, bold=True)
    _, band_th = fonts.measure("ALERT", band_size, bold=True)
    band_h = int(band_th + 12)

    placer = ChipPlacer(w, h, margin=4)
    if show_alert_band:
        placer.reserve(0, 0, w, band_h)
    if feed_down:
        placer.reserve(0, h - band_h, w, band_h)
    show_panel = panel is not None and surface.has_layer("info-panel")
    if show_panel:
        rect = panel_mod.panel_reserve(surface)
        if rect:
            placer.reserve(*rect)
    home_label = "HOME" if surface.shared_reduction() else \
        str((cfg.get("home") or {}).get("label") or "HOME")
    hl_size = surface.font_floor(int(round(11 * scale)))
    hl_w, hl_h = fonts.measure(home_label, hl_size, bold=True)
    placer.reserve(int(hx) - 14, int(hy) - 14,
                   int(hl_w + 30), int(max(hl_h, 28)))

    # -- aircraft -------------------------------------------------------
    home_airport = (cfg.get("airports") or {}).get("home_airport")
    fresh_s = float(sec.get("fix_freshness_s", 90))
    marker_size = max(7.0, 11.0 * scale)
    placed = []
    for ac in (state or {}).get("aircraft") or []:
        try:
            lat, lon, age = _display_pos(ac, generated_at, sec)
        except Exception:
            continue
        x, y = projector.project(lat, lon)
        if not projector.in_frame(x, y, margin=40):
            continue
        stale = age > fresh_s
        color = pal["stale"] if stale else \
            _relation_color(ac, home_airport, pal)
        if str(ac.get("category") or "").lower().startswith("heli"):
            _draw_helicopter(draw, x, y, marker_size, color, stale,
                             surface)
        elif stale:
            _draw_plane(draw, x, y, ac.get("heading_deg"),
                        marker_size, None, outline=color)
        else:
            _draw_plane(draw, x, y, ac.get("heading_deg"),
                        marker_size, color)
        placed.append((ac, x, y))

    # -- chips ----------------------------------------------------------
    placed.sort(key=lambda t: (t[0].get("dist_km") is None,
                               t[0].get("dist_km") or 0.0))
    if surface.chip_lines > 0:
        s1 = surface.font_floor(int(round(13 * scale)))
        s2 = surface.font_floor(int(round(11 * scale)))
        disp_cfg = cfg.get("display") or {}
        icons_on = disp_cfg.get("type_icons", True)
        logos_dir = disp_cfg.get("logos_dir")
        if icons_on and not logos_dir:
            try:
                from render.basemap import data_dir as _dd
                candidate = os.path.join(_dd(cfg), "logos")
                logos_dir = candidate if os.path.isdir(candidate) \
                    else None
            except Exception:
                logos_dir = None
        count = 0
        for ac, x, y in placed:
            if count >= surface.max_labels:
                break
            texts = _chip_lines(ac, surface.chip_lines)
            if not texts:
                continue
            lines = [(texts[0], s1)] + [(t, s2) for t in texts[1:]]
            cw, chh = chip_size(lines, fonts.measure)
            icon, icon_kind = (None, None)
            if icons_on:
                icon, icon_kind = type_icons.chip_icon(
                    ac.get("callsign"), ac.get("type_code"),
                    helicopter=bool(ac.get("is_helicopter")),
                    logos_dir=logos_dir, size_px=140)
            icon_box = 0
            if icon is not None:
                icon_box = max(12, min(_icon_cap(scale), chh - 6))
                cw += icon_box + 8
            if not placer.fits(cw, chh):
                continue
            cx, cy = placer.place(int(round(x)), int(round(y)), cw, chh)
            draw.rounded_rectangle(
                [cx, cy, cx + cw, cy + chh], radius=4,
                fill=pal["chip_bg"] + (225,), outline=pal["chip_border"])
            ty = cy + 3
            for i, (text, size) in enumerate(lines):
                draw.text((cx + 7, ty), text,
                          font=fonts.get_font(size, bold=(i == 0)),
                          fill=pal["text"] if i == 0 else pal["dim"])
                _, lh = fonts.measure(text, size, bold=(i == 0))
                ty += lh + 1
            if icon is not None:
                icon = icon.resize((icon_box, icon_box),
                                   Image.LANCZOS)
                ix = cx + cw - icon_box - 4
                iy = cy + (chh - icon_box) // 2
                if icon_kind == "type":
                    # The silhouette's shape lives in its alpha;
                    # tint it with the chip's ink so it reads on
                    # dark and light chips alike.
                    ink = Image.new("RGBA", (icon_box, icon_box),
                                    pal["text"] + (255,))
                    img.paste(ink, (ix, iy), icon)
                else:
                    img.paste(icon, (ix, iy), icon)
            count += 1
    else:
        # Codes-only surfaces: bare callsign tags, no boxes.
        tag_size = surface.font_floor(int(round(10 * scale)))
        tag_font = fonts.get_font(tag_size)
        for ac, x, y in placed[:24]:
            tag = str(ac.get("callsign") or ac.get("hex") or "")
            if not tag:
                continue
            tw, th = fonts.measure(tag, tag_size)
            tx, ty = placer.place(int(round(x)), int(round(y)), tw, th)
            draw.text((tx, ty), tag, font=tag_font, fill=pal["text"])

    # -- home marker ------------------------------------------------------
    draw.line([(hx - 10, hy), (hx + 10, hy)], fill=pal["accent"],
              width=2)
    draw.line([(hx, hy - 10), (hx, hy + 10)], fill=pal["accent"],
              width=2)
    draw.ellipse([hx - 4, hy - 4, hx + 4, hy + 4],
                 outline=pal["accent"], width=2)
    draw.text((hx + 13, hy - hl_h / 2), home_label,
              font=fonts.get_font(hl_size, bold=True),
              fill=pal["accent"])

    # -- info panel (over the map, under the bands) ----------------------
    if show_panel:
        panel_mod.draw_info_panel(
            img, surface, pal, panel.get("entry"),
            panel.get("context") or [],
            airport_label=panel.get("airport_label"),
            logos_dir=panel.get("logos_dir"))

    # -- alert band -------------------------------------------------------
    if show_alert_band:
        first = alerts[0]
        reasons = first.get("reasons") or []
        if isinstance(reasons, (list, tuple)):
            reasons = ", ".join(str(r) for r in reasons)
        text = "ALERT %s %s" % (first.get("callsign") or
                                first.get("hex") or "?", reasons)
        if len(alerts) > 1:
            text += "  +%d more" % (len(alerts) - 1)
        draw.rectangle([0, 0, w, band_h], fill=pal["alert_bg"])
        draw.text((10, 6), text, font=band_font, fill=pal["alert_text"])

    # -- feed down band -----------------------------------------------------
    if feed_down:
        provider = feed.get("provider") or "feed"
        error = feed.get("error") or ""
        text = "FEED DOWN - %s" % provider
        if error:
            text += ": %s" % error
        draw.rectangle([0, h - band_h, w, h], fill=pal["alert_bg"])
        draw.text((10, h - band_h + 6), text, font=band_font,
                  fill=pal["alert_text"])

    return img


def render_alert_card(alert, cfg, surface):
    """A full-frame alert card for card/page surfaces.

    Big callsign, then what is known: type, route, altitude,
    distance, and why it alerted. Unknown fields say so; the card
    never fills a gap with a guess.
    """
    pal = palette(surface)
    img = Image.new("RGB", surface.size, pal["bg"])
    draw = ImageDraw.Draw(img)
    scale = _scale(surface)
    w, h = surface.size
    ac = alert.get("aircraft") or alert

    head_size = surface.font_floor(int(round(20 * scale)))
    draw.rectangle([0, 0, w, int(head_size * 2.2)], fill=pal["alert_bg"])
    draw.text((14, 8), "ALERT", font=fonts.get_font(head_size, bold=True),
              fill=pal["alert_text"])

    y = int(head_size * 2.2) + 18
    cs_size = surface.font_floor(int(round(54 * scale)))
    callsign = str(ac.get("callsign") or alert.get("callsign")
                   or ac.get("hex") or "?")
    draw.text((14, y), callsign,
              font=fonts.get_font(cs_size, bold=True), fill=pal["text"])
    _, csh = fonts.measure(callsign, cs_size, bold=True)
    y += csh + 10

    body = surface.font_floor(int(round(20 * scale)))
    body_font = fonts.get_font(body)
    lines = []
    type_code = ac.get("type_code")
    if type_code:
        lines.append(str(type_code))
    route = ac.get("route") or {}
    org, dst = route.get("origin") or {}, route.get("dest") or {}
    oc, dc = display_code(org), display_code(dst)
    if oc and dc:
        route_line = "%s to %s" % (oc, dc)
        cities = " (%s to %s)" % (org.get("city"), dst.get("city")) \
            if org.get("city") and dst.get("city") else ""
        lines.append(route_line + cities)
    else:
        lines.append("route unknown")
    alt = ac.get("altitude_ft")
    if alt is not None:
        lines.append("%s ft" % format(int(alt), ","))
    dist = ac.get("dist_km")
    if dist is not None:
        lines.append("%.1f km away" % dist)
    reasons = alert.get("reasons") or []
    if isinstance(reasons, (list, tuple)):
        reasons = ", ".join(str(r) for r in reasons)
    if reasons:
        lines.append(str(reasons))
    for line in lines:
        if y > h - body - 8:
            break
        draw.text((14, y), line, font=body_font, fill=pal["dim"])
        _, lh = fonts.measure(line, body)
        y += lh + 6
    return img
