#!/usr/bin/env python3
"""routes.py - the route resolution chain.

The poller asks here for a route; this module asks the sources
in the order the evidence supports, cheapest trustworthy answer
first:

  1. Probable tail numbers are never resolved (they have no
     published route; see flights/opensky.py is_probable_tail).
  2. The chain's own caches: a callsign cache (7 days; airline
     flight numbers repeat daily) and a per-hex cache (45
     minutes; a fully-null result is trusted for only 10
     minutes, so a transient failure is retried soon).
  3. Flightradar24 live positions (flights/fr24.py), when the
     builder enabled it with their own token: the leg actually
     being flown, observed live, for the whole sector in one
     cached call. First among network sources because the one
     documented failure of the schedule-shaped source below was
     naming the wrong leg of a multi-leg flight number.
  4. adsbdb (flights/adsbdb.py): free, keyless, schedule-shaped.
     Costs nothing; can be wrong about which leg is flying,
     which is why it is not first.
  5. OpenSky (flights/opensky.py): the credit-costing per-
     airframe lookup with its 25 km acceptance gate, its own
     caches, and the reserve floor. Last because it is the only
     step that spends a budget.

A route is returned only when a source actually reported it.
Every step failing means {"origin": None, "dest": None,
"source": None}: unknown, drawn as unknown, never filled in
from schedules, direction of travel, or hope. See
docs/honesty.md rule 3.

Every returned route also carries "source": the name of the
step that produced it ("fr24", "adsbdb", or "opensky"), kept
through the chain's caches, so a state file can name the
actual source per resolution instead of a fixed label for the
whole chain. (Ported from the reference deployment, where a
hardcoded route-source string survived a source change and
made two reviews conclude the new source was never wired.)
"""
import json
import os
import time

from flights import adsbdb, fr24, opensky

CALLSIGN_CACHE_TTL_S = 7 * 24 * 3600
HEX_CACHE_TTL_S = 45 * 60
NULL_HEX_TTL_S = 10 * 60
UNKNOWN_ROUTE = {"origin": None, "dest": None, "source": None}


class RouteChain:
    """Stateful chain: the FR24 sector source and the chain
    caches live here so a long-running poller asks each question
    once. Caches persist to route_cache.json in the data dir."""

    def __init__(self, cache_dir, transport=None):
        self.cache_dir = cache_dir
        self.transport = transport
        self.fr24 = fr24.Fr24Routes(cache_dir, transport=transport)

    # -- chain caches (one JSON file, two maps) --

    def _cache_path(self):
        return os.path.join(self.cache_dir, "route_cache.json")

    def _read_cache(self):
        try:
            with open(self._cache_path()) as f:
                data = json.load(f)
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}

    def _write_cache(self, data):
        try:
            os.makedirs(self.cache_dir, exist_ok=True)
            path = self._cache_path()
            tmp = path + ".tmp"
            with open(tmp, "w") as f:
                json.dump(data, f)
            os.replace(tmp, path)
        except Exception:
            pass

    @staticmethod
    def _with_source(route):
        """A cached route, normalised to always carry its
        source (caches written before source naming have none:
        None, honestly unknown provenance)."""
        out = dict(route or {})
        out.setdefault("source", None)
        return out

    @staticmethod
    def _route_from_codes(origin_code, dest_code):
        if not origin_code and not dest_code:
            return None
        return {"origin": opensky.airport_ref(origin_code),
                "dest": opensky.airport_ref(dest_code)}

    # -- public API --

    def resolve(self, callsign, hex_id, ac_lat, ac_lon, cfg,
                home=None, radius_km=30.0, now=None):
        """Resolve a route. Always returns {"origin": <airport
        ref or None>, "dest": <...>, "source": <"fr24" /
        "adsbdb" / "opensky" or None>}; unknown is None, never
        a guess. Never raises."""
        now = time.time() if now is None else now
        cs = (callsign or "").strip().upper() or None
        hex_id = (hex_id or "").strip().lower() or None
        is_tail = bool(cs and opensky.is_probable_tail(cs))
        if is_tail:
            return dict(UNKNOWN_ROUTE)

        cache = self._read_cache()
        cs_cache = cache.setdefault("callsigns", {})
        hex_cache = cache.setdefault("hexes", {})

        if cs:
            hit = cs_cache.get(cs)
            if hit and now - hit.get("resolved_at", 0) \
                    < CALLSIGN_CACHE_TTL_S:
                return self._with_source(hit["route"])
        if hex_id:
            hit = hex_cache.get(hex_id)
            if hit:
                age = now - hit.get("resolved_at", 0)
                route = hit.get("route") or {}
                if age < HEX_CACHE_TTL_S and (
                        route.get("origin") or route.get("dest")
                        or age < NULL_HEX_TTL_S):
                    return self._with_source(route)

        route = None
        # 3. FR24 live positions, by hex.
        if hex_id and home is not None:
            o, d = self.fr24.resolve(hex_id, cfg, home, radius_km,
                                     now)
            route = self._route_from_codes(o, d)
            if route is not None:
                route["source"] = "fr24"
        # 4. adsbdb schedule lookup, by callsign.
        if route is None and cs:
            if ((cfg.get("feeds") or {}).get("adsbdb")
                    or {}).get("enabled", True):
                o, d = adsbdb.resolve_callsign(
                    cs, transport=self.transport)
                route = self._route_from_codes(o, d)
                if route is not None:
                    route["source"] = "adsbdb"
        # 5. OpenSky, with its own caches, gate, and budget.
        if route is None:
            route = opensky.resolve_route(
                cs, hex_id, ac_lat, ac_lon, cfg, self.cache_dir,
                now=now, transport=self.transport)
            if not (route.get("origin") or route.get("dest")):
                route = None
            else:
                route = dict(route)
                route["source"] = "opensky"

        if route is not None:
            if hex_id:
                hex_cache[hex_id] = {"route": route,
                                     "resolved_at": now}
            if cs:
                cs_cache[cs] = {"route": route, "resolved_at": now}
            self._write_cache(cache)
            return route
        if hex_id:
            hex_cache[hex_id] = {"route": dict(UNKNOWN_ROUTE),
                                 "resolved_at": now}
            self._write_cache(cache)
        return dict(UNKNOWN_ROUTE)


# --- module-level convenience API --------------------------------

_chains = {}


def _shared_chain(cache_dir, transport=None):
    key = os.path.abspath(cache_dir)
    chain = _chains.get(key)
    if chain is None:
        chain = RouteChain(cache_dir, transport=transport)
        _chains[key] = chain
    elif transport is not None:
        chain.transport = transport
        chain.fr24.transport = transport
    return chain


def resolve_route(callsign, hex_id, ac_lat, ac_lon, cfg, cache_dir,
                  home=None, radius_km=30.0, now=None,
                  transport=None):
    """Resolve the route for one live aircraft through the
    chain. State is shared per cache_dir across calls."""
    chain = _shared_chain(cache_dir, transport)
    return chain.resolve(callsign, hex_id, ac_lat, ac_lon, cfg,
                         home=home, radius_km=radius_km, now=now)
