#!/usr/bin/env python3
"""first_train.py - the First Train card state machine.

When the first train movement of the service day appears after
the overnight zero-train stretch, mark it once with a small
card (line + destination + time): the first train is the
city's wake-up signal on a window that already counts trains,
and the card turns the 0 in "0 TRAINS" from an absence into an
event.

The state machine is deliberately separate from any renderer:

  * update(vehicles, now) is fed the vehicle list a surface is
    about to draw and returns the card to draw this frame, or
    None. It owns the persisted state (one small JSON file:
    {date, zero_since, fired}).
  * read_card(state_path, now) is the read-only half: another
    surface (the layered page) surfaces the fired card while
    it is inside its show window, exactly what the owning
    surface draws, without touching the state.

Rules, named so a wrong card is diagnosable from the state
file alone: fire once per local date (home.timezone), only on
a zero-to-moving transition whose observed zero stretch lasted
at least min_zero_s (default 90 minutes - the overnight
stretch), and when several trains appear in the same frame
name the one nearest home. The card then shows for show_s
(default 30 minutes) from the fired moment. Any failure
returns None: this card must never break a frame.

Vehicles are plain dicts with lat/lon (or latitude/longitude)
plus whatever identity the transit layer carries: line label
from "line_label" / "line" / "label", destination from
"destination" / "dest" / "headsign". Nothing here knows an
agency, a line name, or a station: those come from the feed.

Stdlib only.
"""
import json
import os
import time
from datetime import datetime
from zoneinfo import ZoneInfo

import sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from common.geo import haversine_km  # noqa: E402

MIN_ZERO_S = 90 * 60    # a movement only counts as the day's
                        # first after this long with no trains
SHOW_S = 30 * 60        # the card stays up this long, once fired


def _load(path):
    try:
        with open(path) as f:
            st = json.load(f)
        return st if isinstance(st, dict) else {}
    except Exception:
        return {}


def _save(path, st):
    try:
        tmp = path + ".tmp"
        with open(tmp, "w") as f:
            json.dump(st, f)
        os.replace(tmp, path)
    except Exception:
        pass


def _latlon(v):
    lat = v.get("lat")
    if lat is None:
        lat = v.get("latitude")
    lon = v.get("lon")
    if lon is None:
        lon = v.get("longitude")
    return lat, lon


def _line_label(v):
    return v.get("line_label") or v.get("line") or v.get("label") or ""


def _dest(v):
    return v.get("destination") or v.get("dest") \
        or v.get("headsign") or ""


def read_card(state_path, now=None, show_s=SHOW_S):
    """The fired card inside its show window, or None.

    Read-only: never writes, never fires. This is the half the
    layered page uses; the owning surface runs update()."""
    if not state_path:
        return None
    now = time.time() if now is None else now
    fired = _load(state_path).get("fired")
    if not fired:
        return None
    try:
        if now - float(fired.get("at", 0)) > show_s:
            return None
    except Exception:
        return None
    return {
        "line": fired.get("line") or "",
        "dest": fired.get("dest") or "",
        "time": fired.get("time") or "",
        "at": fired.get("at"),
    }


class FirstTrainTracker:
    """The owning half of the First Train card (see module doc).

    home is (lat, lon); tz_name is the IANA timezone the
    service day and the card's clock are read in."""

    def __init__(self, state_path, home, tz_name="UTC",
                 min_zero_s=MIN_ZERO_S, show_s=SHOW_S, log_fn=None):
        self.state_path = state_path
        self.home = home
        self.tz = ZoneInfo(tz_name or "UTC")
        self.min_zero_s = min_zero_s
        self.show_s = show_s
        self.log = log_fn or (lambda msg: None)

    def update(self, vehicles, now=None):
        """Feed one frame's drawn vehicles; return the card to
        draw this frame, or None. Never raises."""
        now = time.time() if now is None else now
        try:
            return self._update(vehicles or [], now)
        except Exception as e:  # the card must never break a frame
            self.log("first train check failed: %s" % e)
            return None

    def _update(self, vehicles, now):
        now_local = datetime.fromtimestamp(now, self.tz)
        today = now_local.strftime("%Y-%m-%d")
        st = _load(self.state_path)
        if st.get("date") != today:
            # A new local day clears yesterday's fired card; a
            # zero stretch already in progress carries over
            # midnight.
            st = {"date": today, "zero_since": st.get("zero_since"),
                  "fired": None}
        fired = st.get("fired")
        if fired:
            if now - float(fired.get("at", 0)) <= self.show_s:
                return {
                    "line": fired.get("line") or "",
                    "dest": fired.get("dest") or "",
                    "time": fired.get("time") or "",
                    "at": fired.get("at")}
            return None
        plotted = []
        for v in vehicles:
            lat, lon = _latlon(v)
            if lat is not None and lon is not None:
                plotted.append(v)
        dirty = False
        if plotted:
            zs = st.get("zero_since")
            if zs is not None and now - float(zs) >= self.min_zero_s:
                v = min(plotted, key=lambda u: haversine_km(
                    self.home[0], self.home[1], *_latlon(u)))
                fired = {
                    "at": now,
                    "line": _line_label(v),
                    "dest": _dest(v),
                    "time": now_local.strftime("%I:%M %p %Z")
                    .lstrip("0"),
                }
                st["fired"] = fired
                st["zero_since"] = None
                _save(self.state_path, st)
                self.log("first train: %s to %s at %s after %.0f min "
                         "without trains"
                         % (fired["line"] or "?", fired["dest"] or "?",
                            fired["time"], (now - float(zs)) / 60.0))
                return fired
            if zs is not None:
                st["zero_since"] = None
                dirty = True
        elif st.get("zero_since") is None:
            st["zero_since"] = now
            dirty = True
        if dirty:
            _save(self.state_path, st)
        return None
