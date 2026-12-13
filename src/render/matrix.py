#!/usr/bin/env python3
"""matrix.py - text reductions for tiny displays.

Some surfaces cannot draw a map at all: an LED matrix, a small
character LCD, a text-only e-ink strip. For those, the same data
layer reduces to short lines of text. This module is pure text:
no Pillow, no drawing, just the state and board dicts turned
into strings a tiny display (or a marquee scroller) can show.

The honesty rules still apply at this size: a down feed says
FEED DOWN, an empty sky says so, and nothing is invented to fill
the space.
"""

_COMPASS16 = ("N", "NNE", "NE", "ENE", "E", "ESE", "SE", "SSE",
              "S", "SSW", "SW", "WSW", "W", "WNW", "NW", "NNW")


def compass16(bearing):
    """The 16-point compass name for a bearing in degrees."""
    if bearing is None:
        return ""
    idx = int(round(float(bearing) / 22.5)) % 16
    return _COMPASS16[idx]


def display_code(airport):
    """Short display code for an airport dict.

    IATA when known; otherwise the ICAO code with a leading K
    stripped (the continental-US convention: KSEA shows as SEA).
    """
    if not airport:
        return ""
    iata = airport.get("iata")
    if iata:
        return str(iata).upper()
    icao = str(airport.get("icao") or "").upper()
    if len(icao) == 4 and icao.startswith("K") and icao[1:].isalpha():
        return icao[1:]
    return icao


def _alt_hundreds(altitude_ft):
    if altitude_ft is None:
        return None
    return int(round(float(altitude_ft) / 100.0))


def flights_lines(state, max_rows=4):
    """Nearest aircraft as flattened two-line entries.

    Each aircraft contributes two strings:
      "ASA123 A359 125"   callsign, type, altitude in 100s of ft
      "SEA DEN 8.2km S"   route codes, distance, compass point
    Without a known route the second line is just distance and
    compass. A down feed and an empty sky are single explicit
    answers, never a blank or a guess.
    """
    feed = (state or {}).get("feed_status") or {}
    if feed.get("ok") is False:
        return ["FEED DOWN"]
    aircraft = list((state or {}).get("aircraft") or [])
    if not aircraft:
        return ["NO FLIGHTS", "SKY CLEAR"]
    aircraft.sort(key=lambda a: (a.get("dist_km") is None,
                                 a.get("dist_km") or 0.0))
    lines = []
    for ac in aircraft[:max(0, int(max_rows))]:
        head = str(ac.get("callsign") or ac.get("hex") or "?")
        type_code = ac.get("type_code")
        if type_code:
            head += " " + str(type_code)
        alt = _alt_hundreds(ac.get("altitude_ft"))
        if alt is not None:
            head += " %d" % alt
        lines.append(head)
        dist = ac.get("dist_km")
        dist_txt = "%.1fkm" % dist if dist is not None else ""
        compass = compass16(ac.get("bearing_deg"))
        route = ac.get("route") or {}
        org = display_code(route.get("origin"))
        dst = display_code(route.get("dest"))
        if org and dst:
            lines.append(("%s %s %s %s"
                          % (org, dst, dist_txt, compass)).strip())
        else:
            lines.append(("%s %s" % (dist_txt, compass)).strip())
    return lines


def _minutes_text(minutes):
    if minutes is None:
        return ""
    if minutes < 1:
        return "due"
    return "%dm" % int(round(minutes))


def trains_lines(board):
    """One marquee string per stop: "{label}: {route} {mins}, ...".

    When departures carry a direction_id, the string leads with
    the next departure in each direction (the "NB 12:04, SB 12:11"
    shape a rider actually scans for); otherwise it lists the
    next two departures in order.
    """
    out = []
    for stop in board or []:
        label = str(stop.get("label") or "STOP")
        deps = list(stop.get("departures") or [])
        chosen = []
        if deps and all(d.get("direction_id") is not None
                        for d in deps):
            seen = set()
            for d in deps:
                did = d.get("direction_id")
                if did in seen:
                    continue
                seen.add(did)
                chosen.append(d)
                if len(chosen) >= 2:
                    break
        else:
            chosen = deps[:2]
        if not chosen:
            out.append("%s: no departures" % label)
            continue
        parts = []
        for d in chosen:
            txt = ("%s %s" % (d.get("route_label") or d.get("route") or "",
                              _minutes_text(d.get("minutes")))).strip()
            if txt:
                parts.append(txt)
        out.append("%s: %s" % (label, ", ".join(parts)))
    return out
