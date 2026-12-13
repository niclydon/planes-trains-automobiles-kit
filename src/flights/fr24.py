#!/usr/bin/env python3
"""fr24.py - routes from Flightradar24 live positions.

FR24 is the chain's first network source (see flights/routes.py)
because it reports the leg the aircraft is actually flying,
observed live, where schedule-based sources can name a different
leg of the same flight number. One call to the live-positions
endpoint returns every aircraft in a bounding box with its
origin and destination, so the whole sector costs one API call;
the result is cached to a file for CACHE_TTL_S, and a burst of
resolutions in one poll costs that one call.

Two endpoint facts, both verified live in December 2026 and
both easy to get wrong:

  - The API base is https://fr24api.flightradar24.com/api -
    NOT /api/v1. The positions endpoint is
    /live/flight-positions/full under that base.
  - The FR24 edge rejects non-browser user agents with a fake
    maintenance page (HTTP 403). A browser User-Agent header is
    mandatory; without it every call looks like an outage.

The token is the builder's own, from a paid FR24 API tier, read
from the environment variable named by feeds.fr24.token_env.
It is sent as an Authorization bearer header and never appears
in config, code, or logs. Matching is by Mode S hex: FR24's
per-flight lookups take commercial flight numbers, not the ATC
callsigns ADS-B carries, so hex is the only honest join key.

Returns ICAO airport codes (or None); flights/routes.py turns
codes into display records and applies the chain's rules.
"""
import json
import math
import os
import time
import urllib.error
import urllib.request

FR24_API = "https://fr24api.flightradar24.com/api"
POSITIONS_URL = FR24_API + "/live/flight-positions/full"
BROWSER_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
              "AppleWebKit/537.36")
CACHE_TTL_S = 240          # one sector call serves a whole burst
HTTP_TIMEOUT_S = 15
BOUNDS_MARGIN_KM = 25.0    # past the sector edge, for gliding fixes


def _default_transport(method, url, headers, body=None):
    """urllib transport, same contract as flights/opensky.py:
    (status, headers, json_or_None); HTTP errors returned, not
    raised."""
    data = body.encode("utf-8") if body else None
    req = urllib.request.Request(url, data=data, headers=headers,
                                 method=method)
    try:
        with urllib.request.urlopen(req, timeout=HTTP_TIMEOUT_S) as resp:
            raw = resp.read().decode("utf-8")
            return resp.status, dict(resp.headers), \
                (json.loads(raw) if raw else None)
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", "replace")
        try:
            obj = json.loads(raw) if raw else None
        except ValueError:
            obj = None
        return e.code, dict(e.headers or {}), obj


def sector_bounds(home_lat, home_lon, radius_km):
    """FR24 bounds string "N,S,W,E" covering the sector: home
    plus the sector radius and a margin, in degrees."""
    span_km = radius_km + BOUNDS_MARGIN_KM
    dlat = span_km / 111.32
    cos_lat = max(0.2, math.cos(math.radians(home_lat)))
    dlon = span_km / (111.32 * cos_lat)
    return "%.4f,%.4f,%.4f,%.4f" % (
        home_lat + dlat, home_lat - dlat,
        home_lon - dlon, home_lon + dlon)


def parse_positions(payload):
    """A live-positions/full response -> {hex: (origin_icao,
    dest_icao)}. Rows with neither airport are dropped: a
    position without a route is not route data."""
    routes = {}
    for row in (payload or {}).get("data", []) or []:
        hx = (row.get("hex") or "").lower()
        if hx and (row.get("orig_icao") or row.get("dest_icao")):
            routes[hx] = (row.get("orig_icao"), row.get("dest_icao"))
    return routes


class Fr24Routes:
    """Stateful FR24 sector source: one cached sector fetch
    serves every resolution until the TTL runs out."""

    def __init__(self, cache_dir, transport=None):
        self.cache_dir = cache_dir
        self.transport = transport
        self._sector = None   # in-process copy of the last fetch

    def _cache_path(self):
        return os.path.join(self.cache_dir, "fr24_sector.json")

    def _read_cache(self):
        try:
            with open(self._cache_path()) as f:
                data = json.load(f)
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}

    def _write_cache(self, routes, now):
        try:
            os.makedirs(self.cache_dir, exist_ok=True)
            path = self._cache_path()
            tmp = path + ".tmp"
            with open(tmp, "w") as f:
                json.dump({"fetched_at": now,
                           "routes": {h: list(v)
                                      for h, v in routes.items()}}, f)
            os.replace(tmp, path)
        except Exception:
            pass

    def sector_routes(self, cfg, home, radius_km, now=None):
        """{hex: (origin_icao, dest_icao)} for the sector, from
        cache or one API call. {} when FR24 is disabled, no
        token is configured, or the call fails: the chain simply
        moves on to its next source."""
        now = time.time() if now is None else now
        if self._sector is not None:
            return self._sector
        cached = self._read_cache()
        if cached and now - cached.get("fetched_at", 0) < CACHE_TTL_S:
            self._sector = {h: tuple(v) for h, v in
                            (cached.get("routes") or {}).items()}
            return self._sector
        self._sector = {}
        fr_cfg = (cfg.get("feeds") or {}).get("fr24") or {}
        if not fr_cfg.get("enabled"):
            return self._sector
        from common.config import env_value
        token = env_value(fr_cfg, "token_env")
        if not token:
            return self._sector
        url = (POSITIONS_URL + "?bounds=" + sector_bounds(
            home[0], home[1], radius_km))
        headers = {
            "Authorization": "Bearer " + token,
            "User-Agent": BROWSER_UA,     # mandatory; see module doc
            "Accept-Version": "v1",
            "Accept": "application/json",
        }
        try:
            status, _h, payload = (self.transport or _default_transport)(
                "GET", url, headers)
        except Exception:
            return self._sector
        if status != 200 or not isinstance(payload, dict):
            return self._sector
        self._sector = parse_positions(payload)
        self._write_cache(self._sector, now)
        return self._sector

    def resolve(self, hex_id, cfg, home, radius_km, now=None):
        """(origin_icao, dest_icao) for one airframe, or
        (None, None)."""
        routes = self.sector_routes(cfg, home, radius_km, now)
        got = routes.get((hex_id or "").lower())
        if got:
            return got[0], got[1]
        return None, None
