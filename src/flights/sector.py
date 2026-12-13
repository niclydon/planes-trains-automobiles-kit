#!/usr/bin/env python3
"""sector.py - the sector filter and the alert rules.

The sector is the slice of sky the user can actually see from
their window: a bearing window, a maximum distance, and a
maximum altitude. It is a hard filter - an aircraft outside it is
not drawn, not resolved, and not alerted on.

Alert rules are the user's choice (guide ch. 6 names the
tradeoffs). An alert fires once when an aircraft ENTERS the
sector matching a rule, and does not fire again while it stays;
if it leaves and returns, that is a new entry and it fires again.
"""
import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from common.geo import bearing_deg, bearing_in_window, haversine_km


def in_sector(ac, home, sector):
    """True if aircraft dict `ac` is inside the sector.

    ac needs lat, lon, altitude_ft. An aircraft with no altitude
    is not placed (never invent one).
    """
    if ac.get("lat") is None or ac.get("lon") is None:
        return False
    alt = ac.get("altitude_ft")
    if alt is None:
        return False
    if alt > sector.get("max_altitude_ft", 10000):
        return False
    dist = haversine_km(home[0], home[1], ac["lat"], ac["lon"])
    if dist > sector.get("max_distance_km", 30):
        return False
    brg = bearing_deg(home[0], home[1], ac["lat"], ac["lon"])
    return bearing_in_window(brg, sector.get("bearing_deg"))


def distance_km(ac, home):
    return haversine_km(home[0], home[1], ac["lat"], ac["lon"])


class AlertTracker:
    """Edge-triggered alerts: fire on entry, silent while inside."""

    def __init__(self, rules):
        self.rules = rules or {}
        self._inside = set()

    def check(self, hex_id, ac, dist_km, now=None):
        """Return the list of matched rule names, or None.

        Call for every aircraft currently in the sector. The
        first call for a hex that matches any rule returns the
        reasons; later calls return None until the hex leaves
        (prune/forget) and re-enters.
        """
        reasons = []
        r = self.rules
        if r.get("widebody") and ac.get("is_widebody"):
            reasons.append("widebody")
        if r.get("helicopters") and ac.get("category") == "helicopter":
            reasons.append("helicopter")
        within = r.get("within_km")
        if within is not None and dist_km is not None and dist_km <= within:
            reasons.append("within %g km" % within)
        below = r.get("below_ft")
        if (below is not None and ac.get("altitude_ft") is not None
                and ac["altitude_ft"] <= below):
            reasons.append("below %g ft" % below)
        if not reasons:
            return None
        if hex_id in self._inside:
            return None
        self._inside.add(hex_id)
        return reasons

    def forget(self, hex_id):
        self._inside.discard(hex_id)

    def prune(self, active_hexes):
        """Drop hexes no longer in the sector (they left)."""
        self._inside.intersection_update(set(active_hexes))
