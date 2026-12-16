#!/usr/bin/env python3
"""pass_analysis.py - read analysis over the pass ledger.

flights/pass_ledger.py owns the ledger file and its per-tail
queries. This module answers the questions the displays and
the alert path ask of it:

  day_summary    who has been over the house repeatedly TODAY,
                 and what came closest today. "Today" is the
                 calendar day in your configured home timezone
                 (home.timezone), because that is the day the
                 person watching the panel is living; a pass
                 belongs to the day it closed (its end_epoch).
  familiarity    the ledger's verdict on one aircraft: how
                 many closed passes it has in the familiarity
                 window, when it was last here, and the named
                 verdict (first_seen / known / regular).
  alert_priority the alert's surfacing priority from its
                 reasons and its familiarity verdict, with a
                 protected class that familiarity can never
                 deprioritize (below).

Everything is a pure read over pass_ledger.load_passes, whose
incremental cache keeps a re-read after an append proportional
to the appended bytes.

Stdlib only, like the rest of the flights layer.
"""
import time
from datetime import datetime
from zoneinfo import ZoneInfo

from flights import pass_ledger as _ledger

MAX_REPEATS = 3     # panel lines for repeat visitors
MAX_CLOSEST = 3     # panel stat lines for the day's closest


def _iso(epoch):
    return _ledger._iso(epoch)


def day_bounds(now, tz_name="UTC"):
    """(start_epoch, end_epoch, 'YYYY-MM-DD') of the calendar
    day containing `now` in the named timezone."""
    tz = ZoneInfo(tz_name or "UTC")
    dt = datetime.fromtimestamp(now, tz)
    start = dt.replace(hour=0, minute=0, second=0, microsecond=0)
    end = dt.replace(hour=23, minute=59, second=59, microsecond=999999)
    return start.timestamp(), end.timestamp(), dt.strftime("%Y-%m-%d")


def _identity(rec):
    """A pass's visitor identity: registration when the ledger
    knows it, else the hex."""
    reg = (rec.get("registration") or "").strip()
    if reg:
        return reg.upper(), rec.get("hex")
    return (rec.get("hex") or "").upper(), rec.get("hex")


def _dist(rec):
    d = rec.get("min_dist_km")
    if isinstance(d, bool) or not isinstance(d, (int, float)):
        return None
    return float(d)


def day_summary(now=None, path=None, tz_name="UTC"):
    """Today's ledger picture (calendar day in `tz_name`):

      passes_today    closed passes ending today
      repeat_visitors groups with 2+ passes today, most passes
                      first, then most recent; each carries the
                      tail's identity, latest callsign /
                      operator / type, its pass count, its own
                      closest approach today, and its last close
      closest         today's passes with a recorded distance,
                      closest first, regardless of repeats

    A missing or empty ledger is a real all-zero summary."""
    now = time.time() if now is None else now
    start, end, date_local = day_bounds(now, tz_name)
    todays = []
    for rec in _ledger.load_passes(path):
        e = rec.get("end_epoch")
        if isinstance(e, (int, float)) and start <= e <= end:
            todays.append(rec)
    groups = {}
    for rec in todays:
        key, hexid = _identity(rec)
        if not key:
            continue
        g = groups.get(key)
        if g is None:
            g = {"key": key, "hex": hexid, "registration": None,
                 "callsign": None, "operator_display": None,
                 "type_desc": None, "passes": 0, "closest_km": None,
                 "last_end_epoch": None}
            groups[key] = g
        g["passes"] += 1
        d = _dist(rec)
        if d is not None and (g["closest_km"] is None
                              or d < g["closest_km"]):
            g["closest_km"] = d
        e = rec.get("end_epoch")
        if g["last_end_epoch"] is None or e > g["last_end_epoch"]:
            g["last_end_epoch"] = e
            g["registration"] = rec.get("registration")
            calls = rec.get("callsigns") or []
            g["callsign"] = calls[-1] if calls else None
            g["operator_display"] = rec.get("operator_display")
            g["type_desc"] = rec.get("type_desc")
    repeats = [g for g in groups.values() if g["passes"] >= 2]
    repeats.sort(key=lambda g: (-g["passes"],
                                -(g["last_end_epoch"] or 0)))
    for g in repeats:
        g["last_end_iso"] = _iso(g["last_end_epoch"])
    closest = []
    for rec in todays:
        d = _dist(rec)
        if d is None:
            continue
        key, hexid = _identity(rec)
        calls = rec.get("callsigns") or []
        closest.append({
            "key": key, "hex": hexid,
            "registration": rec.get("registration"),
            "callsign": calls[-1] if calls else None,
            "operator_display": rec.get("operator_display"),
            "type_desc": rec.get("type_desc"),
            "min_dist_km": d,
            "end_epoch": rec.get("end_epoch"),
            "end_iso": rec.get("end_iso") or _iso(rec.get("end_epoch")),
        })
    closest.sort(key=lambda c: c["min_dist_km"])
    return {
        "date": date_local,
        "passes_today": len(todays),
        "repeat_visitors": repeats[:MAX_REPEATS],
        "repeat_visitors_total": len(repeats),
        "closest": closest[:MAX_CLOSEST],
    }


# ---------------------------------------------------------------
# Familiarity scoring for the alert path
# ---------------------------------------------------------------

# An aircraft with this many closed passes in the window is a
# regular: its comings and goings are the sector's routine, and
# a cool-reason alert for it (a low pass, a close pass) is
# deprioritized - recorded in full, but downstream consumers
# (the alert-frame capture, any audible ding) stand down. The
# window is a week: long enough that a weekly visitor counts,
# short enough that a tail returning after a month away reads
# as news again.
FAMILIARITY_WINDOW_DAYS = 7
REGULAR_MIN_PASSES = 5

# Reasons that are never deprioritized, whatever the ledger
# says: military traffic, traffic only your own receiver
# hears, and helicopters on a low pass. A helicopter is only
# protected WITH the low reason: a regular medevac shuttle at
# altitude is routine in a way its low pass over the house is
# not. Reason strings are matched loosely (substring, case-
# insensitive) so both the reference deployment's phrasing
# ("below 3,000 ft", "heard only by our receiver") and this
# kit's AlertTracker phrasing ("below 3000 ft") qualify.
_PROTECTED_SUBSTRINGS = ("military", "heard only")


def familiarity(hexid=None, registration=None, now=None, path=None):
    """The ledger's verdict on one aircraft: how many closed
    passes it has in the familiarity window, when it was last
    here, and the named verdict (first_seen / known / regular).
    Built on pass_ledger.ledger_stats, the same figures the
    blurb engine's familiarity prose uses."""
    now = time.time() if now is None else now
    count, last_end, closest_km, _date = _ledger.ledger_stats(
        hexid=hexid, registration=registration,
        days=FAMILIARITY_WINDOW_DAYS, now=now, path=path)
    if count == 0:
        verdict = "first_seen"
    elif count >= REGULAR_MIN_PASSES:
        verdict = "regular"
    else:
        verdict = "known"
    return {
        "verdict": verdict,
        "passes_window": count,
        "window_days": FAMILIARITY_WINDOW_DAYS,
        "last_seen_epoch": last_end,
        "last_seen_iso": _iso(last_end) if last_end else None,
        "closest_km_window": closest_km,
    }


def is_protected(reasons):
    """True when the alert's reasons include a never-deprioritize
    class (see the constants above)."""
    lowered = [str(r).lower() for r in (reasons or [])]
    if any(sub in r for r in lowered for sub in _PROTECTED_SUBSTRINGS):
        return True
    has_heli = any("helicopter" in r for r in lowered)
    has_low = any(r.strip().startswith("below") for r in lowered)
    return has_heli and has_low


def alert_priority(reasons, fam):
    """The alert's surfacing priority from its reasons and its
    familiarity verdict:

      protected  a never-deprioritize reason is present; the
                 verdict is recorded but changes nothing
      low        a regular with no protected reason: recorded
                 in full, deprioritized for surfacing consumers
      high       first-seen in the window: genuinely unusual
                 traffic, gains priority
      normal     everything else, including any alert whose
                 familiarity could not be computed (fam None)

    The priority is a surfacing hint for the alert consumers;
    the alert record itself is written identically either way,
    with its original reasons and the familiarity verdict
    attached, so every decision stays auditable."""
    if is_protected(reasons):
        return "protected"
    if not fam:
        return "normal"
    if fam.get("verdict") == "regular":
        return "low"
    if fam.get("verdict") == "first_seen":
        return "high"
    return "normal"
