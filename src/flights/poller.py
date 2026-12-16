#!/usr/bin/env python3
"""poller.py - the flight poller: feed in, state.json out.

Run it one of three ways:

    python3 -m flights.poller --config config.yaml --once
    python3 -m flights.poller --config config.yaml --burst
    python3 -m flights.poller --config config.yaml --loop

--once   one fetch, one state file (good for cron).
--burst  two fetches 30 seconds apart (smooths a single dropped
         response when run every minute from cron).
--loop   keep polling every sector.poll_interval_s seconds.

Each cycle: fetch positions around home, keep only aircraft
inside the configured sector, resolve routes for them (the
chain in routes.py: Flightradar24 live positions, then the
adsbdb schedule database, then the OpenSky lookup; probable
tail numbers are skipped), identify each aircraft's operator
(enrich.py: your curated operators file over the local FAA
registry index), check the alert rules, build the sky context
block (context.py: home-airport weather, derived runway
configuration, NAS delay status, weather alerts, TFRs), and
write the data directory's state.json atomically (tmp file +
os.replace, so a renderer never reads a half-written file).

When alerts.familiarity is enabled in the config, each alert
also carries the pass ledger's familiarity verdict for the
aircraft and the surfacing priority derived from it
(flights/pass_analysis.py); consumers that surface alerts
(frame capture, audible dings) may stand down for a "low"
priority regular, while protected traffic (military, own-
receiver-only, low helicopters) is never deprioritized.

State file shape:

    {generated_at, home: {lat, lon}, sector, feed_status,
     stale, aircraft: [...], alerts: [...], context: {...},
     route_source, route_sources_used}

Each aircraft is the normalized ADS-B record plus dist_km,
bearing_deg, fix_time (epoch of the fetch that produced the
position), is_widebody, is_helicopter, route ({origin, dest,
source}, each airport an airport record or None, source the
name of the chain step that produced the route or None), and
operator_display / operator_role (the enrichment result, or
None when nothing is known about the operator). The state's
route_source summarises the chain and the sources present in
that state; route_sources_used counts them per source, so a
review can verify from the state file which source actually
resolved the traffic in it.

When the feed fails the state file is still written, with
feed_status.ok false, the error text, an empty aircraft list,
and "stale": true. A down feed is shown as down; the last good
sky is never silently frozen on the display.
"""
import argparse
import json
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from common.config import load_config, home_latlon, sector_cfg
from common.geo import bearing_deg
from flights import adsb, context, enrich, pass_analysis, routes
from flights.aircraft_types import is_helicopter, is_widebody
from flights.sector import AlertTracker, distance_km, in_sector

BURST_GAP_S = 30

_enrichers = {}


def _enricher_for(cfg, data_dir):
    """The process-wide Enricher for this data directory,
    built once (it caches its operators file and opens the
    registry index lazily)."""
    key = os.path.abspath(data_dir)
    if key not in _enrichers:
        _enrichers[key] = enrich.load_enricher(cfg, data_dir)
    return _enrichers[key]


def data_dir_for(cfg):
    """The configured data directory, resolved relative to the
    config file's directory when it is not absolute."""
    raw = (cfg.get("paths") or {}).get("data_dir") or "data"
    if os.path.isabs(raw):
        return raw
    base = (os.path.dirname(os.path.abspath(cfg["_path"]))
            if cfg.get("_path") else os.getcwd())
    return os.path.join(base, raw)


def write_state_atomic(data_dir, state):
    os.makedirs(data_dir, exist_ok=True)
    path = os.path.join(data_dir, "state.json")
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(state, f)
    os.replace(tmp, path)
    return path


def poll_once(cfg, tracker, data_dir):
    """One fetch/filter/resolve/alert cycle. Writes state.json
    and returns the state dict."""
    home = home_latlon(cfg)
    sector = sector_cfg(cfg)
    aircraft, status = adsb.fetch_aircraft(
        cfg, home[0], home[1], sector["fetch_radius_nm"])
    now = time.time()
    state = {
        "generated_at": now,
        "home": {"lat": home[0], "lon": home[1]},
        "sector": sector,
        "feed_status": status,
        "stale": not status["ok"],
        "aircraft": [],
        "alerts": [],
    }
    if status["ok"]:
        kept = []
        for ac in aircraft:
            if not in_sector(ac, home, sector):
                continue
            dist = distance_km(ac, home)
            enriched = dict(ac)
            enriched["dist_km"] = round(dist, 2)
            enriched["bearing_deg"] = round(
                bearing_deg(home[0], home[1], ac["lat"], ac["lon"]), 1)
            enriched["fix_time"] = status["fetched_at"]
            enriched["is_widebody"] = is_widebody(ac.get("type_code"))
            enriched["is_helicopter"] = is_helicopter(
                ac.get("type_code"), ac.get("category"))
            callsign = ac.get("callsign")
            if callsign:
                # The chain skips probable tail numbers itself
                # and returns unknown for them; no callsign at
                # all means no lookup is attempted either.
                enriched["route"] = routes.resolve_route(
                    callsign, ac["hex"], ac["lat"], ac["lon"],
                    cfg, data_dir, home=home,
                    radius_km=sector["max_distance_km"])
            else:
                enriched["route"] = {"origin": None, "dest": None,
                                     "source": None}
            enricher = _enricher_for(cfg, data_dir)
            ident = enricher.enrich(
                registration=ac.get("registration"),
                callsign=callsign, hexid=ac["hex"],
                own_op=ac.get("own_op")) if enricher else None
            enriched["operator_display"] = \
                ident["display"] if ident else None
            enriched["operator_role"] = \
                ident["role"] if ident else None
            # AlertTracker speaks in terms of is_widebody and
            # category == "helicopter"; hand it a copy annotated
            # with the type-based classification.
            track_ac = dict(enriched)
            if enriched["is_helicopter"]:
                track_ac["category"] = "helicopter"
            reasons = tracker.check(ac["hex"], track_ac, dist, now=now)
            if reasons:
                alert = {
                    "hex": ac["hex"], "callsign": callsign,
                    "reasons": reasons, "at": now}
                # Familiarity scoring: the pass ledger's verdict
                # on this tail, attached to the alert with the
                # resulting surfacing priority. The alert is
                # recorded identically either way - reasons
                # intact, verdict auditable - and the consumers
                # (frame capture, any ding) decide what a low
                # priority means. Any failure leaves the alert
                # unprioritized, never blocked. With no ledger
                # configured the fields are simply absent.
                fam_cfg = (cfg.get("alerts") or {}).get(
                    "familiarity") or {}
                if fam_cfg.get("enabled", False):
                    try:
                        ledger_path = os.path.join(
                            data_dir,
                            fam_cfg.get("ledger_file") or "passes.jsonl")
                        fam = pass_analysis.familiarity(
                            hexid=ac["hex"],
                            registration=ac.get("registration"),
                            now=now, path=ledger_path)
                        alert["familiarity"] = fam
                        alert["priority"] = pass_analysis.alert_priority(
                            reasons, fam)
                    except Exception:
                        pass
                state["alerts"].append(alert)
            kept.append(enriched)
        tracker.prune([a["hex"] for a in kept])
        kept.sort(key=lambda a: a["dist_km"])
        state["aircraft"] = kept
        _route_counts = {}
        for _a in kept:
            _st = (_a.get("route") or {}).get("source") or "unknown"
            _route_counts[_st] = _route_counts.get(_st, 0) + 1
        state["route_sources_used"] = _route_counts
        state["route_source"] = (
            "fr24 live positions (primary), then adsbdb, then "
            "opensky (fallback); this state: "
            + (", ".join("%s=%d" % (_k, _route_counts[_k])
                         for _k in sorted(_route_counts))
               or "no aircraft"))
    # The context block describes the airport and the weather,
    # not the feed, so it is built on down cycles too. It never
    # raises by design; the guard here is belt and braces so a
    # context failure can never cost a state write.
    if (cfg.get("context") or {}).get("enabled", True):
        try:
            state["context"] = context.build_context(cfg, data_dir,
                                                     now=now)
        except Exception as e:  # pragma: no cover - defensive
            state["context"] = None
            state["context_error"] = str(e)
    write_state_atomic(data_dir, state)
    return state


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Overhead flight poller: ADS-B feed to state.json")
    parser.add_argument("--config",
                        default=os.environ.get("OVERHEAD_CONFIG",
                                               "config.yaml"))
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--once", action="store_true",
                      help="one poll, then exit (default)")
    mode.add_argument("--burst", action="store_true",
                      help="two polls %d s apart, then exit" % BURST_GAP_S)
    mode.add_argument("--loop", action="store_true",
                      help="poll forever at the configured interval")
    args = parser.parse_args(argv)

    cfg = load_config(args.config)
    data_dir = data_dir_for(cfg)
    tracker = AlertTracker(cfg.get("alerts") or {})
    interval = sector_cfg(cfg)["poll_interval_s"]

    def run_cycle():
        state = poll_once(cfg, tracker, data_dir)
        fs = state["feed_status"]
        print("poll: feed %s, %d in sector, %d alert(s)%s" % (
            "ok" if fs["ok"] else "DOWN (%s)" % fs["error"],
            len(state["aircraft"]), len(state["alerts"]),
            " [stale]" if state["stale"] else ""), flush=True)

    if args.loop:
        while True:
            run_cycle()
            time.sleep(interval)
    elif args.burst:
        run_cycle()
        time.sleep(BURST_GAP_S)
        run_cycle()
    else:
        run_cycle()
    return 0


if __name__ == "__main__":
    sys.exit(main())
