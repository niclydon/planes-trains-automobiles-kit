#!/usr/bin/env python3
"""layered_feed.py - the feed and geometry behind the layered page.

The layered page (display/layered.html, served by
display/layered_server.py) draws nothing itself on the server:
this module shapes the same state the baked renderers consume
(the flights poller's state.json, the transit service's
vehicles and board, the cached rail geometry) into two JSON
documents the page polls:

  geometry  the static overlay's raw material: the basemap
            projection, home pixel, range rings, sector arc and
            radials, runway landing-path lines (finals), the
            rail polylines and stations projected into frame
            pixels, and the reserved furniture rects.
  feed      one cycle of moving traffic: aircraft and train
            rows carrying everything the page's motion model
            and labels need (fixes, headings, glyph categories,
            line colours, place names), the theme decision and
            the basemap it implies, the spotlight/context panel,
            the next-train card, the ticker, and the legend.

  * Scanner alerts ride along as their own feed field: the
    layered server reads the alert producer's file (scanner/
    alert_producer.py), keeps only live high-severity cards,
    and passes them in (build_feed stays pure); the page
    renders them as cards, never merged into the panel or the
    ticker.
  * The First Train card is owned here: the layered server
    runs display/first_train.py's state machine over the same
    vehicle list the feed rows are built from, and passes the
    fired card in (build_feed stays pure). A baked-renderer
    deployment can own the state file instead and have this
    feed surface it read-only - one state file, one card.

Design rules carried from the reference deployment:

  * One state, two surfaces. The feed reads the poller's state
    file; it never polls a feed of its own, so the layered page
    and the baked frame can disagree only by a cycle, never by
    source.
  * Place names, never bare codes, on the moving layer: route
    endpoints resolve through flights/opensky.airport_ref (the
    place-name index), and an unknown airport stays a code -
    a name is never invented.
  * Trains are coloured by line: train_style resolves each
    vehicle against config transit.line_styles (keyed by route
    id or line name) to a tinted glyph category plus the RGB
    the page tints the marker disc with. A line with no style
    keeps the neutral train glyph and no colour: an unknown
    line must not borrow one.
  * A train's drawn point belongs on its own track: each train
    row carries the polyline of its own route (the one its fix
    sits nearest) so the page can interpolate along the line
    and snap the drawn point onto it within snap_px; beyond
    the radius the reported position draws as-is, because a
    feed's published shapes can run off the real track and
    snapping a train onto a wrong shape moves it to a wronger
    place than its own report.
"""
import math
import os
import sys
import time
from datetime import datetime
from zoneinfo import ZoneInfo

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from common import geo  # noqa: E402
from common.config import home_latlon  # noqa: E402
from flights import opensky  # noqa: E402
from render import type_icons  # noqa: E402

OSM_CREDIT = "© OpenStreetMap contributors"

# Category accents (the ring under the glyph): role and shape
# signals the glyph itself does not carry.
ACCENT_MEDEVAC = [224, 49, 49]
ACCENT_POLICE = [59, 110, 246]
ACCENT_HELI = [240, 176, 0]
ACCENT_WIDEBODY = [151, 90, 255]

STALE_STATE_S = 300.0     # older flight state than this: empty sky
DEFAULT_SNAP_M = 250.0    # train snap radius when unconfigured
PANEL_FALLBACK_ROTATE_S = 40  # the no-spotlight panel slot
# alternates between the context lines and the pass-ledger
# picture on this cadence


def page_palette(pal):
    """The page's palette keys, adapted from a themed kit
    palette (render/themes.themed_palette). One adapter so the
    page's vocabulary stays stable while the kit's palette
    names its own keys."""
    def c(key, fallback=(128, 128, 128)):
        v = pal.get(key) or fallback
        return [int(v[0]), int(v[1]), int(v[2])]
    return {
        "CHIP_BG": c("panel_bg"), "CHIP_TX": c("panel_text"),
        "CHIP_SUB": c("panel_sub"), "CHIP_EDGE": c("panel_edge"),
        "OP_COL": c("panel_accent"),
        "COL_ARR": c("arrival"), "COL_DEP": c("departure"),
        "COL_OVF": c("other"), "COL_UNK": c("stale"),
        "COL_SHIP": c("vessel"), "COL_RAIL": c("rail"),
        "RING_COL": c("dim"), "ARC_COL": c("accent"),
        "FIN_COL": c("arrival"), "FIN_TX_COL": c("panel_sub"),
        "HOME_RING_COL": c("accent"), "HOME_DOT_COL": c("panel_text"),
        "STATION_COL": c("panel_text"), "LEADER_COL": c("panel_sub"),
        "GLYPH_COL": c("panel_accent"), "NWS_COL": c("panel_warn"),
        "SRC_COL": c("panel_sub"),
    }


def _hex_rgb(text):
    if not text:
        return None
    text = str(text).lstrip("#")
    if len(text) != 6:
        return None
    try:
        return [int(text[i:i + 2], 16) for i in (0, 2, 4)]
    except ValueError:
        return None


def train_style(route_id, label, cfg):
    """(glyph_cat, line_color, line_label) for one vehicle.

    Resolution order: config transit.line_styles by route id,
    then by line label; a style carries a colour and either an
    explicit glyph category or a slug (train-<slug>). No style:
    the neutral train glyph and no colour.
    """
    styles = (cfg.get("transit") or {}).get("line_styles") or {}
    entry = None
    if route_id is not None:
        entry = styles.get(route_id) or styles.get(str(route_id))
    if entry is None and label:
        entry = styles.get(label)
    line_label = label or (str(route_id) if route_id else None)
    if not entry:
        return "train", None, line_label
    color = _hex_rgb(entry.get("color"))
    glyph = entry.get("glyph")
    if not glyph and entry.get("slug"):
        glyph = "train-%s" % entry["slug"]
    return glyph or "train", color, entry.get("label") or line_label


def flow_for(ac, home_airport):
    """arr / dep / ovf / unk for one aircraft, by its route's
    relation to the home airport (the baked renderer's rule,
    render/sky_map.py's relation colouring, named)."""
    route = ac.get("route") or {}
    if not home_airport:
        return "ovf" if (route.get("origin") or route.get("dest")) \
            else "unk"
    target = str(home_airport).upper()

    def matches(airport):
        if not airport:
            return False
        codes = {str(airport.get("icao") or "").upper(),
                 str(airport.get("iata") or "").upper()}
        return target in codes

    if matches(route.get("dest")):
        return "arr"
    if matches(route.get("origin")):
        return "dep"
    if route.get("origin") or route.get("dest"):
        return "ovf"
    return "unk"


def _endpoint(endpoint):
    """(code, place_name) for a route endpoint dict."""
    if not endpoint:
        return None, None
    code = endpoint.get("iata") or endpoint.get("icao")
    if not code:
        return None, None
    ref = opensky.airport_ref(code) or {}
    return code, ref.get("city") or ref.get("name")


def accent_for(ac):
    role = (ac.get("operator_role") or "").upper()
    if role == "MEDEVAC":
        return ACCENT_MEDEVAC
    if role == "POLICE":
        return ACCENT_POLICE
    if ac.get("is_helicopter"):
        return ACCENT_HELI
    if ac.get("is_widebody"):
        return ACCENT_WIDEBODY
    return None


def aircraft_row(ac, cfg):
    route = ac.get("route") or {}
    o_code, o_name = _endpoint(route.get("origin"))
    d_code, d_name = _endpoint(route.get("dest"))
    home_airport = (cfg.get("airports") or {}).get("home_airport")
    try:
        glyph_cat = type_icons.category_for(
            ac.get("type_code"), helicopter=bool(ac.get("is_helicopter")))
    except Exception:
        glyph_cat = None
    return {
        "hex": (ac.get("hex") or "").lower(),
        "callsign": ac.get("callsign"),
        "type": ac.get("type_code"),
        "type_desc": ac.get("description"),
        "glyph_cat": glyph_cat,
        "lat": ac.get("lat"), "lon": ac.get("lon"),
        "heading_deg": ac.get("heading_deg"),
        "speed_kt": ac.get("ground_speed_kt"),
        "fix_epoch": ac.get("fix_time"),
        "origin": o_code, "dest": d_code,
        "origin_name": o_name, "dest_name": d_name,
        "flow": flow_for(ac, home_airport),
        "operator_display": ac.get("operator_display"),
        "operator_role": ac.get("operator_role"),
        "distance_km": ac.get("dist_km"),
        "alt_ft": ac.get("altitude_ft"),
        "cool": bool(ac.get("cool_reasons")),
        "accent": accent_for(ac),
    }


def _project_line(projector, line):
    return [[round(x, 1), round(y, 1)]
            for x, y in (projector.project(lat, lon)
                         for lat, lon in line)]


def build_geometry(cfg, surface, projector, rail_geometry):
    """The geometry document for one surface (see module doc)."""
    home = home_latlon(cfg)
    hx, hy = projector.project(home[0], home[1])
    mpp = geo.metres_per_pixel(home[0], projector.zoom)
    sector = cfg.get("sector") or {}
    max_km = float(sector.get("max_distance_km") or 30.0)
    rings = [{"r": round(km * 1000.0 / mpp, 1), "label": "%d KM" % km}
             for km in (10, 20, 30) if km <= max_km]
    bearings = sector.get("bearing_deg") or [130, 250]
    radials, arc = [], []
    for b in bearings:
        p = geo.destination_point(home[0], home[1], float(b), max_km)
        radials.append([[round(hx, 1), round(hy, 1)],
                        [round(v, 1) for v in projector.project(*p)]])
    steps = 60
    b0, b1 = float(bearings[0]), float(bearings[1])
    span = (b1 - b0) % 360.0
    for i in range(steps + 1):
        p = geo.destination_point(home[0], home[1],
                                  b0 + span * i / steps, max_km)
        arc.append([round(v, 1) for v in projector.project(*p)])
    finals = []
    for fin in (cfg.get("airports") or {}).get("finals") or []:
        thr = fin.get("threshold")
        if not thr:
            continue
        brg = float(fin.get("bearing_deg") or 0.0)
        outer = geo.destination_point(thr[0], thr[1],
                                      (brg + 180.0) % 360.0, 10.0)
        past = geo.destination_point(thr[0], thr[1], brg, 3.0)
        pts = [_project_line(projector, [outer, past])[0],
               _project_line(projector, [outer, past])[1]]
        finals.append({"pts": pts, "label": fin.get("label") or "",
                       "label_xy": pts[0]})
    rail_lines, rail_styles, stations = {}, {}, []
    routes = (rail_geometry or {}).get("routes") or {}
    for route_id, rec in routes.items():
        lines = [_project_line(projector, line)
                 for line in rec.get("polylines") or []]
        if lines:
            rail_lines[route_id] = lines
            # Line identity for the drawn tracks, resolved from
            # the same line_styles source that colours the
            # trains, so track and train can never drift apart.
            _g, color, label = train_style(route_id, None, cfg)
            rail_styles[route_id] = {"line": label, "color": color}
    for st in (rail_geometry or {}).get("stations") or []:
        if st.get("lat") is not None:
            stations.append([round(v, 1) for v in
                             projector.project(st["lat"], st["lon"])])
    layered = (cfg.get("display") or {}).get("layered") or {}
    snap_m = float(layered.get("train_snap_m", DEFAULT_SNAP_M))
    panel_h = min(330, int(surface.height * 0.34))
    return {
        "width": surface.width, "height": surface.height,
        "projection": {"zoom": projector.zoom,
                       "origin_x": projector.origin_x,
                       "origin_y": projector.origin_y},
        "home_px": [round(hx, 1), round(hy, 1)],
        "home_label": (cfg.get("home") or {}).get("label") or "HOME",
        "rings": rings, "radials": radials, "arc": arc,
        "finals": finals,
        "rail": {"lines": rail_lines, "line_styles": rail_styles,
                 "stations": stations},
        "panel_reserve": [18, surface.height - 72 - panel_h,
                          min(620, int(surface.width * 0.36)), panel_h],
        "strip": {"y": surface.height - 54},
        "snap_px": round(snap_m / mpp, 2),
        "title": {"word": layered.get("title") or "OVERHEAD",
                  "kicker": layered.get("kicker") or "LIVE SKY",
                  "tz": (cfg.get("home") or {}).get("timezone")
                        or "UTC"},
    }


def train_row(veh, cfg, projector, rail_geometry):
    """One train row: fixes, line identity and colour, and the
    projected polyline of its own route nearest its fix."""
    route_id = veh.get("route")
    label = veh.get("label")
    glyph_cat, color, line_label = train_style(route_id, label, cfg)
    polyline = []
    rec = ((rail_geometry or {}).get("routes") or {}).get(route_id) \
        if route_id is not None else None
    if rec and veh.get("lat") is not None:
        best, best_d = None, None
        for line in rec.get("polylines") or []:
            d = geo.point_to_polyline_dist_m(
                (veh["lat"], veh["lon"]), line)
            if best_d is None or d < best_d:
                best, best_d = line, d
        if best:
            polyline = _project_line(projector, best)
    return {
        "id": veh.get("id"), "line": route_id,
        "line_label": line_label, "label": label,
        "glyph_cat": glyph_cat, "line_color": color,
        "lat": veh.get("lat"), "lon": veh.get("lon"),
        "bearing": veh.get("bearing"),
        "fix_epoch": veh.get("t"),
        "prev_lat": veh.get("prev_lat"), "prev_lon": veh.get("prev_lon"),
        "prev_epoch": veh.get("prev_t"),
        "polyline": polyline,
    }


def ticker_for(state):
    """One line of sky context for the strip, from the state's
    context block; every field optional, absent fields skipped."""
    ctx = (state or {}).get("context") or {}
    parts = []
    wx = ctx.get("weather") or {}
    if wx.get("station"):
        bits = [wx["station"]]
        if wx.get("wind"):
            bits.append(str(wx["wind"]))
        if wx.get("flight_category"):
            bits.append(str(wx["flight_category"]))
        parts.append(" ".join(bits))
    rc = ctx.get("runway_config") or {}
    if rc.get("label"):
        parts.append(str(rc["label"]))
    elif rc.get("flow"):
        parts.append("%s flow" % rc["flow"])
    nas = ctx.get("airport_status") or {}
    if nas.get("summary"):
        parts.append(str(nas["summary"]))
    alerts = ctx.get("nws_alerts") or []
    if alerts:
        parts.append("NWS: %s" % (alerts[0].get("event") or "alert"))
    return " · ".join(parts)


def _title_desc(td):
    """The panel type-desc casing rule: shouty all-caps words
    (4+ letters) title-case, the rest passes through, and the
    result is capped at 40 characters."""
    if not td:
        return ""
    td = " ".join(
        w.title() if (w.isalpha() and w.isupper() and len(w) >= 4)
        else w for w in str(td).split())
    if len(td) > 40:
        td = td[:39] + "\u2026"
    return td


def regulars_panel(summary, tz_name="UTC"):
    """The pass-ledger panel: today's repeat visitors as
    lines, the day's closest passes as stat lines, in the
    panel's existing shapes. `summary` is
    flights/pass_analysis.day_summary's output for the
    home-timezone day. None when the ledger holds nothing
    worth showing today."""
    if not summary or not summary.get("passes_today"):
        return None
    lines = []
    for g in summary.get("repeat_visitors") or []:
        tail = g.get("registration") or g.get("callsign") \
            or g.get("key") or "?"
        s = tail
        td = _title_desc(g.get("type_desc"))
        if td:
            s += " \u00b7 " + td
        s += " \u00b7 %d PASSES" % g["passes"]
        if g.get("closest_km") is not None:
            s += " \u00b7 BEST %.1f KM" % g["closest_km"]
        lines.append(s)
    stat_lines = []
    for c in summary.get("closest") or []:
        tail = c.get("registration") or c.get("callsign") \
            or c.get("key") or "?"
        s = "CLOSEST TODAY \u00b7 %s \u00b7 %.1f KM" % (
            tail, c["min_dist_km"])
        if c.get("end_epoch"):
            et = datetime.fromtimestamp(
                float(c["end_epoch"]), ZoneInfo(tz_name))
            s += " \u00b7 " + et.strftime("%-I:%M %p")
        stat_lines.append(s)
    if not lines and not stat_lines:
        return None
    return {"kind": "regulars", "title": "PASS LEDGER \u00b7 TODAY",
            "lines": lines, "stat_lines": stat_lines}


def format_panel(entry, context, airport_label, icon_url=None,
                 logo_url=None, regulars=None):
    """The feed's panel object from the blurbs payload pieces
    (the player's _info_panel parts), or the fallback slot,
    which rotates between the SKY CONTEXT lines and the
    pass-ledger picture (regulars) on PANEL_FALLBACK_ROTATE_S,
    showing whichever exists when only one does."""
    if entry is not None:
        d = entry.get("dossier") or {}
        title = " ".join(x for x in [d.get("callsign"),
                                     d.get("type_desc")] if x)
        sub = None
        o, dst = d.get("origin"), d.get("destination")
        if o or dst:
            def place(code):
                if not code:
                    return None
                ref = opensky.airport_ref(code) or {}
                return ref.get("city") or ref.get("name") or code
            if o and dst:
                sub = "%s to %s" % (place(o), place(dst))
            elif o:
                sub = "FROM %s" % place(o)
            elif dst:
                sub = "TO %s" % place(dst)
        op_line = d.get("operator_display")
        if op_line and d.get("operator_role"):
            op_line = "%s · %s" % (op_line, d["operator_role"])
        stat = entry.get("stat_line")
        return {"kind": "spotlight", "hex": d.get("hex"),
                "title": title or d.get("callsign") or "",
                "sub": sub, "op_line": op_line,
                "blurb": entry.get("blurb"),
                "stat_lines": [stat] if stat else [],
                "logo_url": logo_url, "icon_url": icon_url}
    context_panel = None
    if context:
        label = airport_label or "LOCAL"
        context_panel = {"kind": "context",
                         "title": "SKY CONTEXT \u00b7 %s" % label,
                         "lines": context}
    if context_panel and regulars:
        if int(time.time() // PANEL_FALLBACK_ROTATE_S) % 2 == 0:
            return context_panel
        return regulars
    return context_panel or regulars


def build_feed(cfg, surface, state, vehicles, board, rail_geometry,
               projector, theme_name, theme_why, palette,
               basemap_url, basemap_credit, panel,
               scanner_alerts=None, first_train=None, ledger=None):
    """One feed document (see module doc). Pure: the server
    owns fetching and caching, this owns shaping."""
    now = time.time()
    state = state or {}
    try:
        generated = float(state.get("generated_epoch")
                          or state.get("generated_at") or now)
    except (TypeError, ValueError):
        generated = now
    stale = bool(state.get("stale")) or (now - generated > STALE_STATE_S)
    aircraft = []
    if not stale:
        for ac in state.get("aircraft") or []:
            if ac.get("lat") is None or ac.get("lon") is None:
                continue
            aircraft.append(aircraft_row(ac, cfg))
    trains = [train_row(v, cfg, projector, rail_geometry)
              for v in vehicles or []
              if v.get("lat") is not None and v.get("lon") is not None]
    next_train = None
    for stop in (board or {}).get("stops") or []:
        for dep in stop.get("departures") or []:
            _g, color, line_label = train_style(
                dep.get("route"), None, cfg)
            next_train = {
                "label": stop.get("label"),
                "dest": dep.get("headsign"),
                "minutes": dep.get("minutes_from_now"),
                "line_label": line_label, "line_color": color}
            break
        if next_train:
            break
    legend = [{"label": "ARR", "color": palette["COL_ARR"]},
              {"label": "DEP", "color": palette["COL_DEP"]},
              {"label": "OVERFLY", "color": palette["COL_OVF"]},
              {"label": "NO ROUTE", "color": palette["COL_UNK"]}]
    seen_lines = {}
    for t in trains:
        if t["line_color"] and t["line_label"]:
            seen_lines[t["line_label"]] = t["line_color"]
    for label, color in seen_lines.items():
        legend.append({"label": str(label).upper(), "color": color})
    if not seen_lines:
        legend.append({"label": "TRAINS", "color": palette["COL_RAIL"]})
    return {
        "generated_at": state.get("generated_at"),
        "generated_epoch": generated,
        "theme": {"name": theme_name, "why": theme_why,
                  "palette": palette},
        "basemap_url": basemap_url, "basemap_credit": basemap_credit,
        "counts": {"aircraft": len(aircraft), "trains": len(trains),
                   "vessels": 0},
        "aircraft": aircraft, "trains": trains, "vessels": [],
        "panel": panel, "next_train": next_train,
        "scanner_alerts": scanner_alerts or [],
        "first_train": first_train, "ledger": ledger,
        "ticker": ticker_for(state), "legend": legend,
    }
