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
OpenSky chain in opensky.py; probable tail numbers are skipped),
check the alert rules, and write the data directory's state.json
atomically (tmp file + os.replace, so a renderer never reads a
half-written file).

State file shape:

    {generated_at, home: {lat, lon}, sector, feed_status,
     stale, aircraft: [...], alerts: [...]}

Each aircraft is the normalized ADS-B record plus dist_km,
bearing_deg, fix_time (epoch of the fetch that produced the
position), is_widebody, is_helicopter, and route
({origin, dest}, each an airport record or None).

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
from flights import adsb, opensky
from flights.aircraft_types import is_helicopter, is_widebody
from flights.sector import AlertTracker, distance_km, in_sector

BURST_GAP_S = 30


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
            if callsign and not opensky.is_probable_tail(callsign):
                enriched["route"] = opensky.resolve_route(
                    callsign, ac["hex"], ac["lat"], ac["lon"],
                    cfg, data_dir)
            else:
                # No callsign, or a probable tail number: no route
                # lookup is attempted and none is shown.
                enriched["route"] = {"origin": None, "dest": None}
            # AlertTracker speaks in terms of is_widebody and
            # category == "helicopter"; hand it a copy annotated
            # with the type-based classification.
            track_ac = dict(enriched)
            if enriched["is_helicopter"]:
                track_ac["category"] = "helicopter"
            reasons = tracker.check(ac["hex"], track_ac, dist, now=now)
            if reasons:
                state["alerts"].append({
                    "hex": ac["hex"], "callsign": callsign,
                    "reasons": reasons, "at": now})
            kept.append(enriched)
        tracker.prune([a["hex"] for a in kept])
        kept.sort(key=lambda a: a["dist_km"])
        state["aircraft"] = kept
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
