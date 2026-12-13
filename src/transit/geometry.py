#!/usr/bin/env python3
"""geometry.py - build the cached rail geometry for the map.

Fetches route shapes and station positions from the provider
once and writes data/rail_geometry.json, which the renderer
reads on every frame instead of re-asking the feed:

    {routes: {route_id: {polylines: [[[lat, lon], ...], ...]}},
     stations: [{id, name, lat, lon}, ...]}

Corridor filtering. A route that shares a trunk with sibling
branches (a subway line that forks, a commuter line with two
terminals) returns shapes for every branch. Drawing them all
makes the map claim track the user cannot see and puts markers
on branches no watched train will take. So when
transit.corridor_stations names the stations along the stretch
that matters, a polyline is kept only if it passes within
CORRIDOR_TOLERANCE_M of at least two of them: one station can
sit on the shared trunk, two in a row cannot. Branches fail the
test and drop out. With no corridor stations configured, every
shape is kept as returned.

Stations written to the file are the corridor stations plus
the configured departure-board stops, minus anything in
transit.exclude_stations (the manual override for a station
the corridor rule still lets through, typically a sibling
branch's stop that happens to sit near the trunk).

The file is written atomically (temp file, then rename) so a
renderer never reads a half-written geometry.

Run it after configuring, and again when the agency changes
its shapes:

    python3 -m transit.geometry --config config.yaml
"""
import argparse
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from common.config import load_config  # noqa: E402
from common.geo import point_to_polyline_dist_m  # noqa: E402
from transit.factory import make_provider  # noqa: E402

CORRIDOR_TOLERANCE_M = 300
MIN_CORRIDOR_STATIONS = 2
GEOMETRY_FILENAME = "rail_geometry.json"


def _passes_corridor(line, corridor_pts):
    """True if the polyline passes near at least
    MIN_CORRIDOR_STATIONS distinct corridor stations."""
    hits = 0
    for pt in corridor_pts:
        if point_to_polyline_dist_m(pt, line) <= CORRIDOR_TOLERANCE_M:
            hits += 1
            if hits >= MIN_CORRIDOR_STATIONS:
                return True
    return False


def build_geometry(cfg, provider, data_dir):
    """Fetch shapes and stations, write rail_geometry.json,
    and return the geometry dict that was written."""
    transit = cfg.get("transit") or {}
    routes = list(transit.get("routes") or [])
    corridor_ids = list(transit.get("corridor_stations") or [])
    exclude = set(transit.get("exclude_stations") or [])
    stop_ids = [s.get("id") for s in transit.get("stops") or []
                if s.get("id")]

    # Station positions: needed both for the corridor test and
    # for the stations section of the output.
    wanted_ids = []
    for sid in corridor_ids + stop_ids:
        if sid not in wanted_ids and sid not in exclude:
            wanted_ids.append(sid)
    stations = provider.stops_info(wanted_ids)
    by_id = {s["id"]: s for s in stations}
    corridor_pts = [(by_id[s]["lat"], by_id[s]["lon"])
                    for s in corridor_ids if s in by_id]

    out_routes = {}
    for route_id in routes:
        lines = provider.shapes(route_id)
        if corridor_pts:
            lines = [ln for ln in lines
                     if _passes_corridor(ln, corridor_pts)]
        out_routes[route_id] = {
            "polylines": [[[lat, lon] for lat, lon in ln]
                          for ln in lines],
        }

    geometry = {
        "routes": out_routes,
        "stations": [by_id[s] for s in wanted_ids if s in by_id],
    }

    os.makedirs(data_dir, exist_ok=True)
    path = os.path.join(data_dir, GEOMETRY_FILENAME)
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(geometry, f)
    os.replace(tmp, path)
    return geometry


def _data_dir(cfg):
    raw = (cfg.get("paths") or {}).get("data_dir") or "data"
    if os.path.isabs(raw):
        return raw
    base = os.path.dirname(cfg.get("_path") or ".")
    return os.path.join(base, raw)


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="Build data/rail_geometry.json from the "
                    "configured transit provider.")
    ap.add_argument("--config", required=True,
                    help="path to config.yaml")
    args = ap.parse_args(argv)
    cfg = load_config(args.config)
    data_dir = _data_dir(cfg)
    provider = make_provider(cfg, data_dir)
    geometry = build_geometry(cfg, provider, data_dir)
    counts = {r: len(v["polylines"])
              for r, v in geometry["routes"].items()}
    print("wrote %s: routes %s, %d stations"
          % (os.path.join(data_dir, GEOMETRY_FILENAME), counts,
             len(geometry["stations"])))
    return 0


if __name__ == "__main__":
    sys.exit(main())
