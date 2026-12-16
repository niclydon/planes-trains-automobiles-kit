#!/usr/bin/env python3
"""context.py - the world around the sky: weather, runways, delays.

The poller writes one "context" object into state.json beside
the aircraft: the home airport's current weather (METAR/TAF),
a runway configuration derived from the wind, the FAA's
delay-program status for the airport, and active weather alerts
for the home point. Renderers and tools may show any of it;
none of it is aircraft data, and none of it is invented:

  - Every block names its source and its fetch time.
  - Each source is fetched at most once per CACHE_TTL_S and
    cached as its raw payload in the data directory. A failed
    refresh serves the last good cache, marked stale with its
    original fetch time; with no cache the block is None and
    the failure is recorded in the context's "errors" map.
  - build_context() never raises: a dead source can never
    break the poll loop or blank the aircraft fields.

Sources (all free, no key):

  METAR/TAF   aviationweather.gov's data API
              (https://aviationweather.gov/data/api):
              /api/data/metar and /api/data/taf for the
              configured station.
  NAS status  https://nasstatus.faa.gov/api/airport-status-information
              - the AIRPORT_STATUS_INFORMATION XML behind
              fly.faa.gov's NAS status pages (the legacy
              xmlAirportStatus.jsp now redirects there).
  NWS alerts  https://api.weather.gov/alerts/active?point=<lat>,<lon>
              (US only; the National Weather Service API asks
              for a descriptive User-Agent, which this module
              sends).
  TFR list    https://tfr.faa.gov/tfrapi/exportTfrList
              (the FAA TFR API's full active list; summary rows
              only - notam id, type, facility, state, description,
              creation date, and NO geometry; there is no detail
              endpoint. Sector relevance is therefore resolved
              by place name, see parse_tfr_list)

The runway configuration is a wind-geometry HEURISTIC over the
runway table in your config (airports.runways): every end is
ranked by headwind component, the winners are grouped into a
traffic flow by their heading's compass octant, and the flow's
longest ends are named the likely arrival/departure runways.
It is labelled "derived" everywhere it appears and is never
the tower's actual configuration: real towers also run
noise-abatement and traffic-driven configurations no wind rule
can see. Confidence degrades honestly (calm or variable wind,
a near-tie between flows, or a heavy crosswind all lower it).
"""
import json
import math
import os
import time
import urllib.request
import xml.etree.ElementTree as ET

CACHE_TTL_S = 300  # sources update hourly-ish at fastest
USER_AGENT = "Overhead/1.0 (personal home flight display)"
HTTP_TIMEOUT_S = 20

AWC_API = "https://aviationweather.gov/api/data"
NAS_URL = "https://nasstatus.faa.gov/api/airport-status-information"
NWS_API = "https://api.weather.gov/alerts/active"
TFR_URL = "https://tfr.faa.gov/tfrapi/exportTfrList"

# Compass octants by heading, for grouping runway ends into
# traffic flows. Each octant is centred on its compass point
# (north spans 337.5-22.5, northeast 22.5-67.5, and so on); the
# flow name is the direction the aircraft travel over the ground
# on that heading.
_OCTANTS = ((22.5, "north"), (67.5, "northeast"), (112.5, "east"),
            (157.5, "southeast"), (202.5, "south"),
            (247.5, "southwest"), (292.5, "west"),
            (337.5, "northwest"))


def flow_name(heading_deg):
    """The compass-octant name for a runway heading."""
    h = float(heading_deg) % 360.0
    for limit, name in _OCTANTS:
        if h < limit:
            return name
    return "north"


def _iso(epoch):
    if epoch is None:
        return None
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(epoch))


def _load_json(path, default):
    try:
        with open(path) as f:
            return json.load(f)
    except Exception:
        return default


def _save_json(path, obj):
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(obj, f, indent=1, sort_keys=True)
    os.replace(tmp, path)


def _http_get(url, accept=None):
    headers = {"User-Agent": USER_AGENT}
    if accept:
        headers["Accept"] = accept
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=HTTP_TIMEOUT_S) as resp:
        return resp.read().decode("utf-8", "replace")


def _cached_fetch(cache_path, now, fetch_fn):
    """-> (payload, fetched_at, stale, error). Serves the file
    cache inside the TTL; on a failed refresh serves the last
    good cache marked stale; (None, None, False, error) when
    nothing is usable."""
    cached = _load_json(cache_path, {})
    payload = cached.get("payload")
    fetched_at = cached.get("fetched_at")
    if payload is not None and fetched_at is not None \
            and now - fetched_at < CACHE_TTL_S:
        return payload, fetched_at, False, None
    try:
        fresh = fetch_fn()
    except Exception as e:
        if payload is not None:
            return payload, fetched_at, True, "refresh failed: %s" % e
        return None, None, False, str(e)
    try:
        _save_json(cache_path, {"fetched_at": now, "payload": fresh})
    except Exception:
        pass  # an uncacheable payload still serves this cycle
    return fresh, now, False, None


# ---------------------------------------------------------------- weather

def _num_or_none(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _parse_visib(v):
    """AWC reports visibility as a number or a string like '10+'."""
    if v is None:
        return None, None
    if isinstance(v, (int, float)):
        return float(v), str(v)
    s = str(v).strip()
    return _num_or_none(s.rstrip("+")), s


def _ceiling_ft(clouds):
    """Lowest BKN/OVC/VV layer base (ft AGL), or None."""
    bases = []
    for c in clouds or []:
        if c.get("cover") in ("BKN", "OVC", "VV") \
                and c.get("base") is not None:
            bases.append(c["base"])
    return min(bases) if bases else None


def _flight_category(ceiling_ft, vis_mi, api_cat=None):
    if api_cat:
        return api_cat
    if ceiling_ft is not None and ceiling_ft < 500 or \
            vis_mi is not None and vis_mi < 1:
        return "LIFR"
    if ceiling_ft is not None and ceiling_ft < 1000 or \
            vis_mi is not None and vis_mi < 3:
        return "IFR"
    if ceiling_ft is not None and ceiling_ft <= 3000 or \
            vis_mi is not None and vis_mi <= 5:
        return "MVFR"
    return "VFR"


def parse_metar(rows):
    """One AWC METAR JSON row -> the weather block's metar dict."""
    if not rows:
        return None
    m = rows[0]
    wdir = m.get("wdir")
    if isinstance(wdir, str):
        wdir = None if wdir.upper() == "VRB" else _num_or_none(wdir)
    vis_mi, vis_raw = _parse_visib(m.get("visib"))
    ceiling = _ceiling_ft(m.get("clouds"))
    altim_hpa = _num_or_none(m.get("altim"))
    return {
        "obs_time": m.get("reportTime"),
        "obs_epoch": m.get("obsTime"),
        "type": m.get("metarType"),
        "wind_dir_deg": int(wdir) if wdir is not None else None,
        "wind_kt": _num_or_none(m.get("wspd")),
        "gust_kt": _num_or_none(m.get("wgst")),
        "visibility_mi": vis_mi,
        "visibility_raw": vis_raw,
        "ceiling_ft": ceiling,
        "cover": m.get("cover"),
        "clouds": [{"cover": c.get("cover"), "base_ft": c.get("base")}
                   for c in m.get("clouds") or []],
        "flight_category": _flight_category(ceiling, vis_mi,
                                            m.get("fltCat")),
        "temp_c": _num_or_none(m.get("temp")),
        "dewpoint_c": _num_or_none(m.get("dewp")),
        "altimeter_hpa": altim_hpa,
        "altimeter_inhg": round(altim_hpa * 0.02953, 2)
        if altim_hpa is not None else None,
        "raw": m.get("rawOb"),
    }


def parse_taf(rows):
    """One AWC TAF JSON row -> the weather block's taf dict."""
    if not rows:
        return None
    t = rows[0]
    periods = []
    for f in (t.get("fcsts") or [])[:8]:
        vis_mi, _ = _parse_visib(f.get("visib"))
        wdir = f.get("wdir")
        if isinstance(wdir, str):
            wdir = None if wdir.upper() == "VRB" else _num_or_none(wdir)
        periods.append({
            "from": _iso(f.get("timeFrom")),
            "to": _iso(f.get("timeTo")),
            "change": f.get("fcstChange"),
            "wind_dir_deg": int(wdir) if wdir is not None else None,
            "wind_kt": _num_or_none(f.get("wspd")),
            "gust_kt": _num_or_none(f.get("wgst")),
            "visibility_mi": vis_mi,
            "ceiling_ft": _ceiling_ft(f.get("clouds")),
        })
    return {
        "issued": t.get("issueTime"),
        "valid_from": _iso(t.get("validTimeFrom")),
        "valid_to": _iso(t.get("validTimeTo")),
        "periods": periods,
        "raw": t.get("rawTAF"),
    }


# ------------------------------------------------------- runway heuristic

def _runway_rows(runways):
    """Normalize the config runway table to (end, heading, length)
    tuples, skipping malformed entries."""
    out = []
    for r in runways or []:
        try:
            out.append((str(r["end"]), float(r["heading_deg"]),
                        float(r.get("length_ft") or 0)))
        except Exception:
            continue
    return out


def derive_runway_config(metar, runways):
    """Wind-geometry heuristic for the likely runway configuration.

    Ranks every runway end by headwind component for the observed
    wind, groups the winners into a traffic flow (by heading
    octant), and splits the flow's ends into likely arrival /
    departure runways (longest first). DERIVED, never the tower's
    actual word; see the module docstring.
    """
    rows = _runway_rows(runways)
    base = {
        "derived": True,
        "basis": "wind geometry over the configured runway set; "
                 "heuristic, not the tower's actual configuration",
        "wind": None,
        "flow": None,
        "arrival_runways": [],
        "departure_runways": [],
        "candidates": [],
    }
    if not rows:
        base["confidence"] = "low"
        base["reason"] = "no runway table configured " \
                         "(airports.runways); nothing to derive from"
        return base
    if not metar:
        base["confidence"] = "low"
        base["reason"] = "no weather observation available"
        return base
    wdir = metar.get("wind_dir_deg")
    wspd = metar.get("wind_kt")
    wgst = metar.get("gust_kt")
    base["wind"] = {"dir_deg": wdir, "speed_kt": wspd, "gust_kt": wgst}
    if wdir is None or wspd is None or wspd < 3:
        base["confidence"] = "low"
        base["reason"] = "calm or variable wind; tower may run any " \
                         "configuration (noise abatement, traffic)"
        return base
    headings = {end: hdg for end, hdg, _len in rows}
    cands = []
    for end, hdg, length in rows:
        rel = math.radians(wdir - hdg)
        cands.append({
            "runway": end,
            "length_ft": length,
            "headwind_kt": round(wspd * math.cos(rel), 1),
            "crosswind_kt": round(abs(wspd * math.sin(rel)), 1),
        })
    usable = [c for c in cands if c["headwind_kt"] > 0]
    usable.sort(key=lambda c: (-c["headwind_kt"], -c["length_ft"]))
    base["candidates"] = usable
    if not usable:
        base["confidence"] = "low"
        base["reason"] = "no runway end has a headwind component"
        return base
    end_to_flow = {end: flow_name(hdg) for end, hdg, _l in rows}
    best = usable[0]
    flow = end_to_flow[best["runway"]]
    base["flow"] = flow
    in_flow = [c for c in usable if end_to_flow[c["runway"]] == flow]
    in_flow.sort(key=lambda c: -c["length_ft"])
    base["arrival_runways"] = [c["runway"] for c in in_flow[:2]]
    rest = [c["runway"] for c in in_flow[2:]]
    if rest:
        base["departure_runways"] = rest
    else:
        others = [c for c in usable if end_to_flow[c["runway"]] != flow]
        base["departure_runways"] = [others[0]["runway"]] if others else []
    # Confidence: how squarely the wind picks this flow over the
    # runner-up flow, in angular terms (a headwind-margin test
    # would conflate that with raw wind speed), tempered by the
    # crosswind the chosen flow has to swallow.
    def _offset(c):
        return abs((wdir - headings[c["runway"]] + 180) % 360 - 180)
    flow_offset = min(_offset(c) for c in in_flow)
    other_offsets = [_offset(c) for c in usable
                     if end_to_flow[c["runway"]] != flow]
    advantage = (min(other_offsets) - flow_offset) if other_offsets \
        else 180.0
    cross = max((c["crosswind_kt"] for c in in_flow), default=0.0)
    if wspd >= 10 and flow_offset <= 25 and advantage >= 15 \
            and cross <= 20:
        conf = "high"
    elif wspd >= 5 and flow_offset <= 45 and advantage >= 8:
        conf = "medium"
    else:
        conf = "low"
    base["confidence"] = conf
    base["reason"] = ("wind %03d at %s kt; best-aligned flow %s "
                      "(%d deg off the wind, %d deg better aligned "
                      "than the next flow, crosswind up to %s kt)"
                      % (wdir, wspd, flow, flow_offset, advantage,
                         cross))
    return base


# ------------------------------------------------------------- NAS status

def _child_text(el, tag):
    child = el.find(tag)
    return child.text.strip() if child is not None and child.text else None


def parse_nas_status(xml_text, airport):
    """AIRPORT_STATUS_INFORMATION XML -> the airport_status block.

    Handles every Delay_type the feed publishes (ground delay
    programs, ground stops, general arrival/departure delays,
    airport closures): leaf record elements carrying an <ARPT>
    child for this airport become programs. Absence of the
    airport in every list is the feed's own statement that no
    program is in effect, and is reported as exactly that."""
    root = ET.fromstring(xml_text)
    programs = []
    for dtype in root.iter("Delay_type"):
        name = _child_text(dtype, "Name") or ""
        for el in dtype.iter():
            if _child_text(el, "ARPT") != airport:
                continue
            entry = {"kind": name}
            for tag in ("Reason", "Avg", "Max", "EndTime", "Start",
                        "Reopen"):
                v = _child_text(el, tag)
                if v:
                    entry[tag.lower()] = v
            for ad in el.iter("Arrival_Departure"):
                detail = {"type": ad.get("Type")}
                for tag in ("Min", "Max", "Trend"):
                    v = _child_text(ad, tag)
                    if v:
                        detail[tag.lower()] = v
                entry.setdefault("delays", []).append(detail)
            # iter() also yields the Delay_type and list containers,
            # which share descendant ARPTs; only leaf record elements
            # (Ground_Delay, Ground_Stop, Delay, Airport) qualify.
            if el.tag in ("Ground_Delay", "Ground_Stop", "Delay",
                          "Airport"):
                programs.append(entry)
    return {
        "airport": airport,
        "programs_in_effect": bool(programs),
        "summary": "programs in effect" if programs
                   else "no programs in effect",
        "programs": programs,
        "feed_updated": _child_text(root, "Update_Time"),
        "source": NAS_URL,
    }


# -------------------------------------------------------------- NWS alerts

def parse_nws_alerts(geojson):
    """api.weather.gov GeoJSON -> compact alert list."""
    out = []
    for feat in (geojson or {}).get("features") or []:
        p = feat.get("properties") or {}
        out.append({
            "event": p.get("event"),
            "severity": p.get("severity"),
            "headline": p.get("headline"),
            "expires": p.get("expires") or p.get("ends"),
            "area": p.get("areaDesc"),
        })
    return out[:10]


# ----------------------------------------------------------------- bundle

def _context_cfg(cfg):
    return cfg.get("context") or {}


def _station(cfg):
    ccfg = _context_cfg(cfg)
    station = ccfg.get("station") or \
        (cfg.get("airports") or {}).get("home_airport")
    return str(station).strip().upper() if station else None


def _nas_airport(cfg):
    ccfg = _context_cfg(cfg)
    if ccfg.get("nas_airport"):
        return str(ccfg["nas_airport"]).strip().upper()
    station = _station(cfg)
    if not station:
        return None
    # NAS status keys airports by their FAA identifier: for a
    # CONUS ICAO code that is the code without the leading K
    # (KSEA -> SEA). Anything else is used as-is.
    if len(station) == 4 and station.startswith("K"):
        return station[1:]
    return station


def _alerts_point(cfg):
    ccfg = _context_cfg(cfg)
    point = ccfg.get("alerts_point")
    if point:
        return float(point[0]), float(point[1])
    home = cfg.get("home") or {}
    return float(home["lat"]), float(home["lon"])


# ------------------------------------------------------------------- TFRs

# The TFR list carries no geometry, so sector relevance cannot be
# computed from coordinates: it is resolved by place name. A row
# qualifies when its state matches the configured home state and
# its description names one of the configured sector places (the
# towns and neighbourhoods inside your sector, listed in
# context.tfr_places in your config). What this filter cannot
# see, honestly: a TFR centred just outside the named places
# with a radius reaching in, and statewide / nationwide notices
# (excluded by design - the standing nationwide notices would
# make the display line permanent noise). TFRs are rare in most
# sectors; when one is active over your home it is usually a VIP
# movement or an event, which is exactly the "why is the sky
# weird" answer this block exists for.


def _tfr_cfg(cfg):
    return _context_cfg(cfg).get("tfr") or {}


def _tfr_places(cfg):
    """The configured sector place names, lowercased, as a set."""
    names = _tfr_cfg(cfg).get("places") or []
    return {str(n).strip().lower() for n in names if str(n).strip()}


def _tfr_state(cfg):
    st = _tfr_cfg(cfg).get("state")
    return str(st).strip().upper() if st else None


def _tfr_place(description, places):
    """The place a TFR description names: the text before the
    first comma ("Exampletown, WA" -> "Exampletown"), or None
    when the description leads with a state or a date instead of
    a place (statewide notices). A bare state code is not a
    place; a configured place name in the head slot is."""
    if not description:
        return None
    head = description.strip().split(",", 1)[0].strip()
    if not head or len(head) <= 2:
        return head if head and head.lower() in places else None
    return head


def parse_tfr_list(rows, state, places):
    """exportTfrList rows -> the sector-relevant TFRs.

    A row qualifies when its state matches `state` and its
    description names one of `places` (see the section comment
    for the method and its limits). The description is carried
    through trimmed, as the feed gives it: it holds the type's
    plain reason text and the active window in words."""
    out = []
    for r in rows or []:
        if state and (r.get("state") or "").strip().upper() != state:
            continue
        desc = (r.get("description") or "").strip()
        place = _tfr_place(desc, places)
        if place is None or place.lower() not in places:
            continue
        out.append({
            "notam_id": r.get("notam_id"),
            "type": r.get("type"),
            "place": place,
            "state": r.get("state"),
            "facility": r.get("facility"),
            "description": desc,
            "creation_date": r.get("creation_date"),
        })
    return out


def build_context(cfg, cache_dir, now=None, fetchers=None):
    """The state file's "context" object. Never raises: a failing
    source leaves its block null and a note in "errors".

    fetchers, for tests, maps "weather" / "nas" / "nws" / "tfr"
    to zero-argument callables returning the raw payload (a dict
    of AWC rows, the NAS XML text, the NWS GeoJSON dict, the TFR
    list rows).
    """
    if now is None:
        now = time.time()
    fetchers = fetchers or {}
    station = _station(cfg)
    nas_airport = _nas_airport(cfg)
    runways = (cfg.get("airports") or {}).get("runways") or []
    errors = {}

    # -- weather --
    weather = None
    metar_url = taf_url = None
    if station:
        metar_url = "%s/metar?ids=%s&format=json" % (AWC_API, station)
        taf_url = "%s/taf?ids=%s&format=json" % (AWC_API, station)

        def fetch_weather():
            if "weather" in fetchers:
                return fetchers["weather"]()
            return {"metar": json.loads(_http_get(metar_url)),
                    "taf": json.loads(_http_get(taf_url))}

        payload, fetched_at, stale, err = _cached_fetch(
            os.path.join(cache_dir, "context_weather_cache.json"),
            now, fetch_weather)
        if err:
            errors["weather"] = err
        if payload is not None:
            metar = parse_metar(payload.get("metar"))
            if metar is None:
                errors["weather"] = "METAR response held no %s row" \
                    % station
            else:
                weather = {
                    "station": station,
                    "metar": metar,
                    "taf": parse_taf(payload.get("taf")),
                    "source": metar_url,
                    "fetched_at": fetched_at,
                    "stale": stale,
                }
    else:
        errors["weather"] = "no home airport configured " \
                            "(airports.home_airport); weather skipped"

    # -- runway configuration (derived) --
    runway = None
    if weather is not None:
        try:
            runway = derive_runway_config(weather.get("metar"), runways)
            runway["source"] = "derived from %s METAR wind " \
                               "(aviationweather.gov)" % station
            runway["fetched_at"] = weather.get("fetched_at")
            runway["stale"] = weather.get("stale", False)
        except Exception as e:
            errors["runway_config"] = str(e)

    # -- NAS status --
    status = None
    if nas_airport:
        def fetch_nas():
            if "nas" in fetchers:
                return fetchers["nas"]()
            return _http_get(NAS_URL)

        payload, fetched_at, stale, err = _cached_fetch(
            os.path.join(cache_dir, "context_nas_cache.json"),
            now, fetch_nas)
        if err:
            errors["airport_status"] = err
        if payload is not None:
            try:
                status = parse_nas_status(payload, nas_airport)
                status["fetched_at"] = fetched_at
                status["stale"] = stale
            except Exception as e:
                errors["airport_status"] = \
                    "NAS status parse failed: %s" % e
    else:
        errors["airport_status"] = "no home airport configured; " \
                                   "NAS status skipped"

    # -- NWS alerts (US) --
    alerts = None
    alerts_fetched_at = None
    nws_url = None
    try:
        lat, lon = _alerts_point(cfg)
        nws_url = "%s?point=%.4f,%.4f" % (NWS_API, lat, lon)

        def fetch_nws():
            if "nws" in fetchers:
                return fetchers["nws"]()
            return json.loads(_http_get(nws_url,
                                        accept="application/geo+json"))

        payload, alerts_fetched_at, _stale, err = _cached_fetch(
            os.path.join(cache_dir, "context_nws_cache.json"),
            now, fetch_nws)
        if err:
            errors["nws_alerts"] = err
        if payload is not None:
            alerts = parse_nws_alerts(payload)
    except Exception as e:
        errors["nws_alerts"] = str(e)

    # -- TFRs (FAA temporary flight restrictions) --
    tfr = None
    tfr_state = _tfr_state(cfg)
    tfr_places = _tfr_places(cfg)
    if "tfr" not in _context_cfg(cfg):
        pass  # TFR locality is opt-in; unconfigured stays silent
    elif _tfr_cfg(cfg).get("enabled", True) and (tfr_state or tfr_places):
        def fetch_tfr():
            if "tfr" in fetchers:
                return fetchers["tfr"]()
            return json.loads(_http_get(TFR_URL))

        payload, tfr_fetched_at, tfr_stale, err = _cached_fetch(
            os.path.join(cache_dir, "context_tfr_cache.json"),
            now, fetch_tfr)
        if err:
            errors["tfr"] = err
        if payload is not None:
            tfr = {
                "tfrs": parse_tfr_list(payload, tfr_state, tfr_places),
                "active_total": len(payload)
                if isinstance(payload, list) else None,
                "source": TFR_URL,
                "fetched_at": tfr_fetched_at,
                "stale": tfr_stale,
            }
    elif _tfr_cfg(cfg).get("enabled", True):
        errors["tfr"] = "TFR locality configured without places " \
                        "(context.tfr.places); TFRs skipped"

    return {
        "weather": weather,
        "runway_config": runway,
        "airport_status": status,
        "nws_alerts": alerts,
        "nws_source": nws_url,
        "tfr": tfr,
        "fetched_at": {
            "weather": weather.get("fetched_at") if weather else None,
            "runway_config": runway.get("fetched_at") if runway else None,
            "airport_status": status.get("fetched_at") if status
            else None,
            "nws_alerts": alerts_fetched_at,
            "tfr": tfr.get("fetched_at") if tfr else None,
        },
        "errors": errors,
    }
