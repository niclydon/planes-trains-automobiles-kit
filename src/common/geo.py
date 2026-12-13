#!/usr/bin/env python3
"""geo.py - shared geographic math for Overhead.

Pure functions, no configuration, no geography of any particular
place. Everything here is used by the poller (sector filtering),
the renderers (projection onto a cached basemap), and the transit
geometry builder (polyline handling).

Conventions: latitudes/longitudes in decimal degrees, distances
in kilometres unless a name says otherwise, bearings in degrees
clockwise from north (0 = north, 90 = east).
"""
import math

EARTH_R_KM = 6371.0


def haversine_km(lat1, lon1, lat2, lon2):
    """Great-circle distance between two points, in km."""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = (math.sin(dp / 2) ** 2
         + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2)
    return 2 * EARTH_R_KM * math.asin(math.sqrt(a))


def bearing_deg(lat1, lon1, lat2, lon2):
    """Initial bearing from point 1 to point 2, degrees 0..360."""
    dl = math.radians(lon2 - lon1)
    p1, p2 = math.radians(lat1), math.radians(lat2)
    y = math.sin(dl) * math.cos(p2)
    x = (math.cos(p1) * math.sin(p2)
         - math.sin(p1) * math.cos(p2) * math.cos(dl))
    return (math.degrees(math.atan2(y, x)) + 360.0) % 360.0


def destination_point(lat, lon, bearing, dist_km):
    """Point reached travelling dist_km from (lat, lon) on bearing."""
    d = dist_km / EARTH_R_KM
    b = math.radians(bearing)
    p1 = math.radians(lat)
    l1 = math.radians(lon)
    p2 = math.asin(math.sin(p1) * math.cos(d)
                   + math.cos(p1) * math.sin(d) * math.cos(b))
    l2 = l1 + math.atan2(math.sin(b) * math.sin(d) * math.cos(p1),
                         math.cos(d) - math.sin(p1) * math.sin(p2))
    return math.degrees(p2), math.degrees(l2)


def bearing_in_window(bearing, window):
    """True if bearing is inside [min, max] (window may wrap north).

    A window like [350, 20] wraps through 0; [90, 270] does not.
    A window of [0, 360] (or a missing window) means the full circle.
    """
    if not window:
        return True
    lo, hi = float(window[0]), float(window[1])
    if hi - lo >= 360.0:
        return True
    b = bearing % 360.0
    if lo <= hi:
        return lo <= b <= hi
    return b >= lo or b <= hi


# ------------------------------------------------------- Web Mercator --

def global_px(lat, lon, zoom):
    """Global pixel coordinates at a (possibly fractional) zoom."""
    scale = 256 * (2 ** zoom)
    x = (lon + 180.0) / 360.0 * scale
    rad = math.radians(lat)
    y = ((1.0 - math.log(math.tan(rad) + 1.0 / math.cos(rad)) / math.pi)
         / 2.0 * scale)
    return x, y


def inv_latlon(x, y, zoom):
    """Inverse of global_px."""
    scale = 256 * (2 ** zoom)
    lon = x / scale * 360.0 - 180.0
    n = math.pi - 2.0 * math.pi * y / scale
    lat = math.degrees(math.atan(math.sinh(n)))
    return lat, lon


def metres_per_pixel(lat, zoom):
    """Ground metres per pixel at a latitude and fractional zoom."""
    return 156543.03392 * math.cos(math.radians(lat)) / (2 ** zoom)


def zoom_for_mpp(lat, mpp):
    """Fractional zoom that yields mpp metres/pixel at latitude."""
    return math.log2(156543.03392 * math.cos(math.radians(lat)) / mpp)


class Projector:
    """Projects lat/lon into a rendered frame.

    Built from basemap metadata of the form written by
    render/build_basemap.py: {zoom, origin_x, origin_y, width,
    height}. origin_x/origin_y are the global-pixel coordinates
    of the frame's top-left corner at the effective zoom.
    """

    def __init__(self, meta):
        self.meta = meta
        self.zoom = float(meta["zoom"])
        self.scale = 256 * (2 ** self.zoom)
        self.origin_x = float(meta["origin_x"])
        self.origin_y = float(meta["origin_y"])
        self.width = int(meta["width"])
        self.height = int(meta["height"])

    def project(self, lat, lon):
        x = (lon + 180.0) / 360.0 * self.scale - self.origin_x
        rad = math.radians(lat)
        y = ((1.0 - math.log(math.tan(rad) + 1.0 / math.cos(rad))
              / math.pi) / 2.0 * self.scale - self.origin_y)
        return x, y

    def unproject(self, x, y):
        return inv_latlon(self.origin_x + x, self.origin_y + y, self.zoom)

    def in_frame(self, x, y, margin=30):
        return (-margin <= x <= self.width + margin
                and -margin <= y <= self.height + margin)


# ------------------------------------------------------------ polylines --

def decode_polyline(text, precision=5):
    """Decode a Google encoded polyline into [(lat, lon), ...]."""
    pts = []
    idx = 0
    lat = lon = 0
    factor = 10 ** precision
    n = len(text)
    while idx < n:
        for which in range(2):
            shift = 0
            val = 0
            while True:
                b = ord(text[idx]) - 63
                idx += 1
                val |= (b & 0x1F) << shift
                shift += 5
                if b < 0x20:
                    break
            delta = -(val >> 1) if (val & 1) else (val >> 1)
            if which == 0:
                lat += delta
            else:
                lon += delta
        pts.append((lat / factor, lon / factor))
    return pts


def point_to_polyline_dist_m(pt, line):
    """Minimum distance in metres from pt (lat, lon) to a polyline.

    Uses a local flat-earth frame around the point; accurate at the
    scales these maps work at (tens of km).
    """
    kx = 111320.0 * math.cos(math.radians(pt[0]))
    ky = 110540.0

    def xy(p):
        return ((p[1] - pt[1]) * kx, (p[0] - pt[0]) * ky)

    best = None
    prev = None
    for p in line:
        x, y = xy(p)
        if prev is not None:
            px, py = prev
            dx, dy = x - px, y - py
            seg2 = dx * dx + dy * dy
            t = 0.0 if seg2 == 0 else max(
                0.0, min(1.0, -(px * dx + py * dy) / seg2))
            d = math.hypot(px + t * dx, py + t * dy)
            if best is None or d < best:
                best = d
        prev = (x, y)
    if best is None and line:
        x, y = xy(line[0])
        best = math.hypot(x, y)
    return best if best is not None else float("inf")
