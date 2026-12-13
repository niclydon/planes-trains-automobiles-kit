#!/usr/bin/env python3
"""server.py - the flights MCP service ("overhead-flights").

A thin query layer over the poller's state file and the OpenSky
resolver, so other programs (renderers, chat assistants, phone
widgets) can ask about the sky without reading files or knowing
the feed details:

    flights_sector   {}            current state.json content
    flights_route    {callsign}    resolved route for a callsign
    flights_aircraft {hex}         most recent flight record for
                                   one airframe (OpenSky estimate,
                                   labelled as such)
    flights_board    {limit}       compact nearest-first board:
                                   [{callsign, type, alt_ft,
                                     dist_km, bearing, origin,
                                     dest}]

Run:  python3 -m flights.server --config config.yaml
Host/port come from services.flights_mcp in config; the shared
secret env var name from services.secret_env. The config path
falls back to the OVERHEAD_CONFIG environment variable.
"""
import argparse
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from common.config import load_config
from common.mcp_base import McpServer, ToolError
from flights import opensky
from flights.poller import data_dir_for

VERSION = "1.0.0"

TOOL_PROPERTIES = {
    "callsign": {"type": "string"},
    "hex": {"type": "string"},
    "lat": {"type": "number"},
    "lon": {"type": "number"},
    "limit": {"type": "integer"},
}


class FlightsService:
    def __init__(self, cfg):
        self.cfg = cfg
        self.data_dir = data_dir_for(cfg)
        self.state_path = os.path.join(self.data_dir, "state.json")

    # -- helpers --

    def read_state(self):
        try:
            with open(self.state_path) as f:
                return json.load(f)
        except FileNotFoundError:
            raise ToolError(
                "no flight state yet: run the poller first "
                "(python3 -m flights.poller --config config.yaml --once)")
        except ValueError:
            raise ToolError("flight state file is unreadable (mid-write?)")

    @staticmethod
    def _route_code(endpoint):
        """Board display code for a route endpoint: IATA when the
        airport is known, else the ICAO code, else None."""
        if not endpoint:
            return None
        return endpoint.get("iata") or endpoint.get("icao")

    # -- tools --

    def flights_sector(self, args):
        """The poller's current state: aircraft in the sector
        with routes, alerts from the last cycle, feed status."""
        return self.read_state()

    def flights_route(self, args):
        """Resolve one callsign's route through the OpenSky chain.
        Optional hex/lat/lon improve the per-hex fallback step."""
        callsign = (args.get("callsign") or "").strip()
        if not callsign:
            raise ToolError("flights_route needs a callsign")
        route = opensky.resolve_route(
            callsign, args.get("hex"), args.get("lat"), args.get("lon"),
            self.cfg, self.data_dir)
        return {"callsign": callsign.upper(),
                "probable_tail": opensky.is_probable_tail(callsign),
                "route": route}

    def flights_aircraft(self, args):
        """Most recent flight record for one airframe by Mode S
        hex code. Origin/dest are OpenSky estimates."""
        hex_id = (args.get("hex") or "").strip()
        if not hex_id:
            raise ToolError("flights_aircraft needs a hex code")
        flight = opensky.recent_flight(hex_id, self.cfg, self.data_dir)
        return {"hex": hex_id.lower(), "flight": flight}

    def flights_board(self, args):
        """Compact board of the sector, nearest first."""
        try:
            limit = int(args.get("limit") or 10)
        except (TypeError, ValueError):
            raise ToolError("limit must be an integer")
        state = self.read_state()
        rows = []
        for ac in state.get("aircraft") or []:
            route = ac.get("route") or {}
            rows.append({
                "callsign": ac.get("callsign"),
                "type": ac.get("type_code"),
                "alt_ft": ac.get("altitude_ft"),
                "dist_km": ac.get("dist_km"),
                "bearing": ac.get("bearing_deg"),
                "origin": self._route_code(route.get("origin")),
                "dest": self._route_code(route.get("dest")),
            })
        rows.sort(key=lambda r: (r["dist_km"] is None,
                                 r["dist_km"] or 0))
        return {"generated_at": state.get("generated_at"),
                "feed_ok": (state.get("feed_status") or {}).get("ok"),
                "aircraft": rows[:max(0, limit)]}


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Overhead flights MCP service")
    parser.add_argument("--config",
                        default=os.environ.get("OVERHEAD_CONFIG",
                                               "config.yaml"))
    args = parser.parse_args(argv)
    cfg = load_config(args.config)
    svc = FlightsService(cfg)
    svc_cfg = (cfg.get("services") or {}).get("flights_mcp") or {}
    server = McpServer(
        "overhead-flights", VERSION,
        tools={
            "flights_sector": (
                "Current flight state: aircraft in the sector with "
                "routes, alerts, and feed status.",
                svc.flights_sector),
            "flights_route": (
                "Resolve the route (origin/destination) for one "
                "callsign. Unknown stays unknown.",
                svc.flights_route),
            "flights_aircraft": (
                "Most recent flight record for one airframe by "
                "Mode S hex code; endpoints are estimates.",
                svc.flights_aircraft),
            "flights_board": (
                "Compact nearest-first board of the sector: "
                "callsign, type, altitude, distance, bearing, "
                "origin, destination.",
                svc.flights_board),
        },
        port=svc_cfg.get("port", 8077),
        bind_host=svc_cfg.get("host", "127.0.0.1"),
        secret_env=(cfg.get("services") or {}).get("secret_env"),
        audit_path=os.path.join(svc.data_dir, "flights-mcp-audit.jsonl"),
    )
    server.run(properties=TOOL_PROPERTIES)
    return 0


if __name__ == "__main__":
    sys.exit(main())
