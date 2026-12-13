#!/usr/bin/env python3
"""train_map.py - draw the railway: lines, stations, vehicles.

Vehicle positions follow the same honesty rule as the sky map:
a vehicle is drawn between its two most recent real fixes,
interpolated along the track geometry, and never extrapolated
past the newest fix. When the transit package's own
interpolator is importable it is used; otherwise a local
along-track interpolation (same contract) stands in.
"""
import hashlib
import math
import os
import sys

from PIL import Image, ImageDraw

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from common import geo  # noqa: E402
from render import fonts  # noqa: E402
from render.palette import map_color, palette  # noqa: E402

# Fixed route colours, assigned by a stable hash of the route id
# so a given line keeps its colour across frames and restarts.
_ROUTE_BASE = [
    (228, 84, 84), (84, 160, 228), (84, 200, 120), (240, 180, 70),
    (180, 110, 230), (80, 210, 200), (240, 120, 170), (150, 190, 90),
]


def route_color(route_id, surface):
    digest = hashlib.md5(str(route_id).encode("utf-8")).digest()
    base = _ROUTE_BASE[digest[0] % len(_ROUTE_BASE)]
    return map_color(base, surface)


def _cumulative(line):
    """Cumulative km along a polyline, per vertex."""
    out = [0.0]
    for i in range(1, len(line)):
        out.append(out[-1] + geo.haversine_km(line[i - 1][0],
                                              line[i - 1][1],
                                              line[i][0], line[i][1]))
    return out


def _point_at(line, cum, dist_km):
    """(lat, lon, bearing_deg) at dist_km along a polyline."""
    if dist_km <= 0 or len(line) == 1:
        p = line[0]
        nxt = line[1] if len(line) > 1 else line[0]
        return p[0], p[1], geo.bearing_deg(p[0], p[1], nxt[0], nxt[1])
    if dist_km >= cum[-1]:
        p, prv = line[-1], line[-2]
        return p[0], p[1], geo.bearing_deg(prv[0], prv[1], p[0], p[1])
    for i in range(1, len(cum)):
        if cum[i] >= dist_km:
            seg = cum[i] - cum[i - 1]
            frac = 0.0 if seg == 0 else (dist_km - cum[i - 1]) / seg
            lat = line[i - 1][0] + (line[i][0] - line[i - 1][0]) * frac
            lon = line[i - 1][1] + (line[i][1] - line[i - 1][1]) * frac
            brg = geo.bearing_deg(line[i - 1][0], line[i - 1][1],
                                  line[i][0], line[i][1])
            return lat, lon, brg
    p = line[-1]
    return p[0], p[1], 0.0


def _project_onto(line, cum, lat, lon):
    """Arc distance (km) of the closest point on the polyline."""
    best_d = None
    best_s = 0.0
    kx = 111320.0 * math.cos(math.radians(lat))
    ky = 110540.0

    def xy(p):
        return ((p[1] - lon) * kx, (p[0] - lat) * ky)

    for i in range(1, len(line)):
        ax, ay = xy(line[i - 1])
        bx, by = xy(line[i])
        dx, dy = bx - ax, by - ay
        seg2 = dx * dx + dy * dy
        t = 0.0 if seg2 == 0 else max(0.0, min(1.0,
                                               -(ax * dx + ay * dy)
                                               / seg2))
        px, py = ax + t * dx, ay + t * dy
        d = math.hypot(px, py)
        if best_d is None or d < best_d:
            best_d = d
            best_s = cum[i - 1] + t * (cum[i] - cum[i - 1])
    return best_s


def _interp_along_line(vehicle, geometry, now):
    """Local along-track interpolation between two real fixes.

    Returns (lat, lon, bearing_deg). Falls back to the newest
    fix when there is no usable pair or no matching geometry.
    """
    lat, lon = float(vehicle["lat"]), float(vehicle["lon"])
    route = (geometry.get("routes") or {}).get(vehicle.get("route"))
    plat, plon = vehicle.get("prev_lat"), vehicle.get("prev_lon")
    t, pt = vehicle.get("t"), vehicle.get("prev_t")
    if not route or plat is None or plon is None or t is None \
            or pt is None or float(t) <= float(pt) or now >= float(t):
        return lat, lon, None
    best = None
    for line in route.get("polylines") or []:
        if len(line) < 2:
            continue
        d = geo.point_to_polyline_dist_m((lat, lon), line)
        if best is None or d < best[0]:
            best = (d, line)
    if best is None:
        return lat, lon, None
    line = best[1]
    cum = _cumulative(line)
    s_prev = _project_onto(line, cum, float(plat), float(plon))
    s_cur = _project_onto(line, cum, lat, lon)
    frac = (float(now) - float(pt)) / (float(t) - float(pt))
    frac = max(0.0, min(1.0, frac))
    s = s_prev + (s_cur - s_prev) * frac
    return _point_at(line, cum, s)


def _vehicle_position(vehicle, geometry, now):
    """Position of a vehicle at `now`, along its route's track.

    Prefers transit.interp.interpolate(line, fix_a, fix_b, t),
    the shared implementation of the two-real-fixes contract;
    falls back to the local equivalent when the transit package
    is not importable. Either way the marker never leaves the
    segment between the two real fixes.
    """
    lat, lon = float(vehicle["lat"]), float(vehicle["lon"])
    plat, plon = vehicle.get("prev_lat"), vehicle.get("prev_lon")
    t, pt = vehicle.get("t"), vehicle.get("prev_t")
    route = (geometry.get("routes") or {}).get(vehicle.get("route"))
    if (route and plat is not None and plon is not None
            and t is not None and pt is not None
            and float(t) > float(pt) and now < float(t)):
        try:
            from transit.interp import interpolate
        except Exception:
            interpolate = None
        if interpolate is not None:
            best = None
            for line in route.get("polylines") or []:
                if len(line) < 2:
                    continue
                d = geo.point_to_polyline_dist_m((lat, lon), line)
                if best is None or d < best[0]:
                    best = (d, line)
            if best is not None:
                fix_a = {"lat": float(plat), "lon": float(plon),
                         "t": float(pt)}
                fix_b = {"lat": lat, "lon": lon, "t": float(t)}
                ilat, ilon = interpolate(best[1], fix_a, fix_b,
                                         float(now))
                brg = None
                if (ilat, ilon) != (plat, plon):
                    brg = geo.bearing_deg(plat, plon, ilat, ilon)
                return ilat, ilon, brg
    return _interp_along_line(vehicle, geometry, now)


def render_rail(vehicles, geometry, cfg, surface, basemap_img,
                projector, now):
    """One rail frame at exactly the surface's size."""
    pal = palette(surface)
    img = basemap_img.convert("RGB")
    if img.size != surface.size:
        img = img.resize(surface.size, Image.LANCZOS)
    img = img.copy()
    if not surface.has_layer("rail"):
        return img
    draw = ImageDraw.Draw(img, "RGBA")
    scale = min(surface.width, surface.height) / 600.0
    geometry = geometry or {}
    routes = geometry.get("routes") or {}

    # -- lines ------------------------------------------------------------
    line_w = max(2, int(round(3 * scale)))
    for route_id, route in routes.items():
        color = route_color(route_id, surface)
        for line in route.get("polylines") or []:
            pts = [projector.project(lat, lon) for lat, lon in line]
            if len(pts) >= 2:
                draw.line(pts, fill=color, width=line_w)

    # -- stations -----------------------------------------------------------
    dot_r = max(2.5, 3.5 * scale)
    name_size = surface.font_floor(int(round(10 * scale)))
    name_font = fonts.get_font(name_size)
    show_names = surface.density in ("full", "reduced")
    for st in geometry.get("stations") or []:
        try:
            x, y = projector.project(float(st["lat"]),
                                     float(st["lon"]))
        except Exception:
            continue
        if not projector.in_frame(x, y, margin=10):
            continue
        draw.ellipse([x - dot_r, y - dot_r, x + dot_r, y + dot_r],
                     fill=pal["bg"], outline=pal["text"], width=1)
        if show_names and st.get("name"):
            draw.text((x + dot_r + 3, y - name_size / 2),
                      str(st["name"]), font=name_font, fill=pal["text"])

    # -- vehicles -------------------------------------------------------------
    label_size = surface.font_floor(int(round(11 * scale)))
    label_font = fonts.get_font(label_size, bold=True)
    for v in vehicles or []:
        try:
            lat, lon, brg = _vehicle_position(v, geometry, now)
        except Exception:
            continue
        x, y = projector.project(lat, lon)
        if not projector.in_frame(x, y, margin=30):
            continue
        color = route_color(v.get("route"), surface)
        label = str(v.get("label") or v.get("id") or "")
        tw, th = fonts.measure(label, label_size, bold=True)
        w = tw + 12
        h = th + 6
        draw.rounded_rectangle([x - w / 2, y - h / 2,
                                x + w / 2, y + h / 2],
                               radius=4, fill=color)
        draw.text((x - tw / 2, y - th / 2), label, font=label_font,
                  fill=pal["bg"])
        if brg is not None:
            tick = 12.0 * scale
            ex = x + tick * math.sin(math.radians(brg))
            ey = y - tick * math.cos(math.radians(brg))
            draw.line([(x, y), (ex, ey)], fill=pal["text"], width=2)
    return img
