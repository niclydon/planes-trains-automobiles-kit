#!/usr/bin/env python3
"""interp.py - moving a vehicle marker between two real fixes.

This is the honesty-critical piece of the transit side. A
vehicle marker may only ever sit:

  * at a position the feed actually reported, or
  * on the track (the route polyline), between the projections
    of two real reported fixes, at the point the elapsed time
    fraction implies.

It never extrapolates past the newest fix, never cuts a corner
off the track, and never follows a path the feed did not
support. When the newest fix is all there is, the marker sits
on it; when a fix goes stale the caller stops asking, and the
renderer drops the marker. A still marker is honest; an
invented moving one is not.

Math is a local flat-earth frame anchored at the polyline's
first point (the same approximation common.geo uses for
point-to-polyline distance), which is accurate at the scale of
a rail corridor. Distances along the line are cumulative sums
of segment lengths in that frame, so projection and playback
agree with each other exactly.
"""
import math


def _frame(line):
    """Convert a [(lat, lon), ...] polyline to flat-earth metres.

    Returns (points_xy, origin) where origin carries what
    _to_latlon needs to convert back.
    """
    lat0, lon0 = line[0]
    kx = 111320.0 * math.cos(math.radians(lat0))
    ky = 110540.0
    pts = [((lon - lon0) * kx, (lat - lat0) * ky) for lat, lon in line]
    return pts, (lat0, lon0, kx, ky)


def _to_latlon(origin, x, y):
    lat0, lon0, kx, ky = origin
    return (lat0 + y / ky, lon0 + x / kx)


def _cumulative(pts):
    """Cumulative distance along pts at each vertex, plus total."""
    cum = [0.0]
    for i in range(1, len(pts)):
        dx = pts[i][0] - pts[i - 1][0]
        dy = pts[i][1] - pts[i - 1][1]
        cum.append(cum[-1] + math.hypot(dx, dy))
    return cum


def project_along(line, lat, lon):
    """Distance in metres along `line` of the point nearest to
    (lat, lon)."""
    if len(line) < 2:
        raise ValueError("project_along needs a polyline of 2+ points")
    pts, (lat0, lon0, kx, ky) = _frame(line)
    cum = _cumulative(pts)
    qx, qy = (lon - lon0) * kx, (lat - lat0) * ky
    best_d2 = None
    best_along = 0.0
    for i in range(1, len(pts)):
        px, py = pts[i - 1]
        dx, dy = pts[i][0] - px, pts[i][1] - py
        seg2 = dx * dx + dy * dy
        if seg2 == 0:
            t = 0.0
        else:
            t = ((qx - px) * dx + (qy - py) * dy) / seg2
            t = max(0.0, min(1.0, t))
        cx, cy = px + t * dx, py + t * dy
        d2 = (qx - cx) ** 2 + (qy - cy) ** 2
        if best_d2 is None or d2 < best_d2:
            best_d2 = d2
            best_along = cum[i - 1] + t * math.sqrt(seg2)
    return best_along


def point_at_distance(line, d_m):
    """The (lat, lon) at distance d_m along `line`.

    Distances outside the line clamp to its ends: asking for a
    point past the end returns the end, never an extension of
    the track that does not exist.
    """
    if len(line) < 2:
        raise ValueError("point_at_distance needs a polyline of 2+ points")
    pts, origin = _frame(line)
    cum = _cumulative(pts)
    total = cum[-1]
    d = max(0.0, min(float(d_m), total))
    for i in range(1, len(pts)):
        if d <= cum[i] or i == len(pts) - 1:
            seg = cum[i] - cum[i - 1]
            t = 0.0 if seg == 0 else (d - cum[i - 1]) / seg
            x = pts[i - 1][0] + t * (pts[i][0] - pts[i - 1][0])
            y = pts[i - 1][1] + t * (pts[i][1] - pts[i - 1][1])
            return _to_latlon(origin, x, y)
    return _to_latlon(origin, pts[-1][0], pts[-1][1])  # unreachable


def interpolate(line, fix_a, fix_b, t):
    """Position at time t between two real fixes, along the line.

    Fixes are dicts {lat, lon, t} with t in epoch seconds.
    t at or before fix_a gives fix_a's position projected onto
    the line; t at or after fix_b gives fix_b's. Between them,
    the distance-along values of the two projections are
    interpolated by the time fraction. There is no branch of
    this function that produces a point beyond either fix.
    """
    d_a = project_along(line, fix_a["lat"], fix_a["lon"])
    if t <= fix_a["t"]:
        return point_at_distance(line, d_a)
    d_b = project_along(line, fix_b["lat"], fix_b["lon"])
    if t >= fix_b["t"] or d_a == d_b:
        return point_at_distance(line, d_b)
    frac = (t - fix_a["t"]) / (fix_b["t"] - fix_a["t"])
    return point_at_distance(line, d_a + frac * (d_b - d_a))
