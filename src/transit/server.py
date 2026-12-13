#!/usr/bin/env python3
"""server.py - the Overhead transit MCP service.

Serves the configured transit provider over the shared MCP
skeleton (common/mcp_base.py): loopback HTTP, a shared-secret
header, /health, and an audit log. Renderers and agents ask
this service; it is the only piece that talks to the agency
feed, so feed rate limits are spent in exactly one place.

Tools:
    transit_departures {stop_id}
        Normalized departures for one stop (see
        providers/base.py for the shape), cached 15 s.
    transit_board {}
        The departure board: for each stop in transit.stops,
        the next 4 departures with minutes_from_now computed at
        call time (never cached into the past).
    transit_vehicles {route?}
        Current vehicle fixes for the configured routes (or one
        route). Each fix carries the previous fix for the same
        vehicle (prev_lat, prev_lon, prev_t) so renderers can
        interpolate the marker along the track between two real
        positions with transit/interp.py. With no previous fix
        yet, prev_* repeats the current fix and interpolation
        is a no-op.
    transit_stops {}
        Info for the configured board stops.

Config comes from --config or the OVERHEAD_CONFIG environment
variable. Host/port come from services.transit_mcp, the shared
secret's env var name from services.secret_env.
"""
import argparse
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from common.config import load_config  # noqa: E402
from common.mcp_base import McpServer, ToolError  # noqa: E402
from transit.factory import make_provider  # noqa: E402
from transit.geometry import _data_dir  # noqa: E402

VERSION = "1.0.0"
DEPARTURES_CACHE_S = 15
VEHICLES_CACHE_S = 5
STOPS_CACHE_S = 300
BOARD_SIZE = 4
BOARD_GRACE_S = 30  # a departure this far past still shows

TOOL_PROPERTIES = {
    "stop_id": {"type": "string",
                "description": "Stop id as the agency feed names it"},
    "route": {"type": "string",
              "description": "Optional route id filter"},
}


class TransitService:
    """Tool implementations, holding the provider and the
    per-vehicle previous-fix state."""

    def __init__(self, cfg, provider):
        self.cfg = cfg
        self.provider = provider
        self.transit_cfg = cfg.get("transit") or {}
        self.server = None  # set by build_server; used for cached()
        self._vehicle_state = {}  # id -> {"cur": fix, "prev": fix|None}

    # -- tools -----------------------------------------------------

    def departures(self, args):
        stop_id = args.get("stop_id")
        if not stop_id:
            raise ToolError("transit_departures needs stop_id")
        return {
            "stop_id": stop_id,
            "departures": self._departures(stop_id),
        }

    def _departures(self, stop_id):
        return self.server.cached(
            ("departures", stop_id), DEPARTURES_CACHE_S,
            lambda: self.provider.departures(stop_id))

    def board(self, args):
        now = time.time()
        stops = []
        for stop in self.transit_cfg.get("stops") or []:
            stop_id = stop.get("id")
            if not stop_id:
                continue
            upcoming = []
            for dep in self._departures(stop_id):
                if dep["predicted"] < now - BOARD_GRACE_S:
                    continue
                row = dict(dep)
                row["minutes_from_now"] = max(
                    0, int(round((dep["predicted"] - now) / 60.0)))
                upcoming.append(row)
                if len(upcoming) >= BOARD_SIZE:
                    break
            stops.append({
                "stop_id": stop_id,
                "label": stop.get("label") or stop_id,
                "departures": upcoming,
            })
        return {"stops": stops}

    def vehicles(self, args):
        route = args.get("route")
        route_ids = [route] if route else None
        key = ("vehicles", tuple(route_ids) if route_ids else None)
        raw = self.server.cached(
            key, VEHICLES_CACHE_S,
            lambda: self.provider.vehicles(route_ids))
        out = []
        for veh in raw:
            prev = self._track(veh)
            out.append({
                "id": veh["id"],
                "route": veh.get("route"),
                "lat": veh["lat"],
                "lon": veh["lon"],
                "bearing": veh.get("bearing"),
                "label": veh.get("label"),
                "t": veh.get("updated_at"),
                "prev_lat": prev["lat"],
                "prev_lon": prev["lon"],
                "prev_t": prev.get("updated_at"),
            })
        return {"vehicles": out}

    def _track(self, veh):
        """Fold one fix into the per-vehicle state and return
        the previous fix (or this fix, when none exists yet).

        A fix only becomes "previous" when a genuinely newer
        fix for the same vehicle arrives; re-serving the same
        fix from cache never shifts the window, so the pair a
        renderer interpolates between is always two distinct
        real reports.
        """
        vid = veh["id"]
        state = self._vehicle_state.get(vid)
        if state is None:
            self._vehicle_state[vid] = {"cur": veh, "prev": None}
            return veh
        cur_t = state["cur"].get("updated_at")
        new_t = veh.get("updated_at")
        if new_t is not None and cur_t is not None and new_t > cur_t:
            state["prev"] = state["cur"]
            state["cur"] = veh
        return state["prev"] or state["cur"]

    def stops(self, args):
        ids = [s.get("id") for s in self.transit_cfg.get("stops") or []
               if s.get("id")]
        found = self.server.cached(
            ("stops", tuple(ids)), STOPS_CACHE_S,
            lambda: self.provider.stops_info(ids))
        return {"stops": found}


def build_server(cfg, data_dir):
    provider = make_provider(cfg, data_dir)
    service = TransitService(cfg, provider)
    services = cfg.get("services") or {}
    mcp_cfg = services.get("transit_mcp") or {}
    secret_env = services.get("secret_env", "OVERHEAD_MCP_SECRET")
    server = McpServer(
        name="overhead-transit",
        version=VERSION,
        tools={
            "transit_departures": (
                "Departures for one stop: route, headsign, "
                "scheduled and predicted epoch times, status, "
                "and a realtime flag (False means the time is "
                "the published schedule, not a live prediction).",
                service.departures),
            "transit_board": (
                "Departure board for the configured stops: the "
                "next departures per stop with minutes_from_now.",
                service.board),
            "transit_vehicles": (
                "Current vehicle positions for the configured "
                "routes, each with its previous fix (prev_lat, "
                "prev_lon, prev_t) for along-track interpolation.",
                service.vehicles),
            "transit_stops": (
                "Names and positions of the configured stops.",
                service.stops),
        },
        port=mcp_cfg.get("port", 8078),
        bind_host=mcp_cfg.get("host", "127.0.0.1"),
        secret_env=secret_env,
        audit_path=os.path.join(data_dir, "transit-mcp-audit.jsonl"),
    )
    service.server = server
    return server


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="Overhead transit MCP service.")
    ap.add_argument("--config",
                    default=os.environ.get("OVERHEAD_CONFIG"),
                    help="path to config.yaml (or set "
                         "OVERHEAD_CONFIG)")
    args = ap.parse_args(argv)
    if not args.config:
        ap.error("--config or OVERHEAD_CONFIG is required")
    cfg = load_config(args.config)
    data_dir = _data_dir(cfg)
    os.makedirs(data_dir, exist_ok=True)
    server = build_server(cfg, data_dir)
    server.run(properties=TOOL_PROPERTIES)
    return 0


if __name__ == "__main__":
    sys.exit(main())
