#!/usr/bin/env python3
"""opensky.py - route resolution via the OpenSky Network.

Knowing where a plane is going turns a dot on the map into a
story, but route data is where flight displays most often start
inventing things. This module's contract is strict:

  - A route is shown only when a source actually reported it.
  - An estimated route is accepted only when the estimate is
    anchored near the aircraft (the 25 km gate below).
  - Anything unverified stays unknown (None), and the map draws
    the aircraft without a route rather than with a guessed one.

Resolution chain for a callsign, cheapest first:

  1. Probable tail numbers (private registrations) are never
     resolved or cached. They have no published route, and
     looking them up wastes credits.
  2. The callsign cache (callsign_routes.json, 7 days): routes
     for scheduled callsigns are stable, so a week is safe.
  3. OpenSky GET /api/routes?callsign= : free where it exists.
     NOTE, verified December 2026: OpenSky has REMOVED this
     endpoint (it answers 404). The step is kept for mirrors or
     older deployments, and the resolver latches it off for the
     process lifetime after the first 404.
  4. OpenSky GET /api/flights/aircraft?icao24= : costs credits,
     so it runs only when the known credit balance is above the
     configured reserve floor. Results are cached 45 minutes
     (hex_flights.json) and the acceptance gate is applied to
     them on every use. NOTE, also verified December 2026:
     flight history is authenticated-only; anonymous requests
     get 403 "You cannot access historical flights". After the
     first 403 the resolver latches the step off rather than
     re-asking a question that cannot be answered anonymously.

The practical consequence, which the guide states plainly:
route coverage needs a free OpenSky account (mode
"authenticated"). Anonymous mode still gives positions, types,
and alerts; routes simply stay unknown, and are drawn as
unknown, until credentials are configured.

Failed lookups are remembered for 10 minutes in memory so a busy
sky does not re-ask the same unanswerable question every poll.

Credits: OpenSky reports the remaining balance in the
X-Rate-Limit-Remaining response header. When seen, it is kept in
memory and persisted to credits.json so the reserve floor
survives restarts. When the balance is unknown, the
credit-costing step still runs in authenticated mode; the
45-minute hex cache is what protects the quota.

Authentication: with feeds.opensky.mode "authenticated" and the
configured client id/secret present in the environment, an
OAuth2 client-credentials token is fetched from the OpenSky
auth server and cached until shortly before it expires. Without
credentials the API is used anonymously. Credentials are read
from the environment only; they never appear in config or code.
"""
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from common.config import env_value
from flights import airport_index, airports

OPENSKY_API = "https://opensky-network.org/api"
TOKEN_URL = ("https://auth.opensky-network.org/auth/realms/"
             "opensky-network/protocol/openid-connect/token")
ROUTES_URL = OPENSKY_API + "/routes"
FLIGHTS_AIRCRAFT_URL = OPENSKY_API + "/flights/aircraft"

CALLSIGN_CACHE_TTL_S = 7 * 24 * 3600     # routes are stable
HEX_FLIGHT_CACHE_TTL_S = 45 * 60         # per-hex flight lookups
NULL_CACHE_TTL_S = 10 * 60               # failed lookups
ESTIMATE_GATE_KM = 25.0                  # acceptance gate
DEFAULT_MIN_CREDITS_RESERVE = 40
TOKEN_EXPIRY_MARGIN_S = 60
USER_AGENT = "Overhead/1.0 (personal home flight display)"
HTTP_TIMEOUT_S = 15

UNKNOWN_ROUTE = {"origin": None, "dest": None}


# --- probable tail numbers ------------------------------------------

_US_TAIL = re.compile(r"^N[0-9]{1,5}[A-Z]{0,2}$")
# Letter-only registries whose marks are prefix + four letters
# (written with or without the hyphen): C-FABC, G-ABCD, D-ABCD,
# F-ABCD. The letters-only body is what keeps airline callsigns
# (which mix in digits early, e.g. DLH2AB) out of this pattern.
_LETTER_TAIL = re.compile(r"^[CGDF]-?[A-Z]{4}$")
# Japan: JA + digits, usually with a trailing letter (JA123A).
_JA_TAIL = re.compile(r"^JA[0-9][A-Z0-9]{1,4}$")
# Australia: VH + three letters (VH-ABC).
_VH_TAIL = re.compile(r"^VH-?[A-Z]{3}$")


def is_probable_tail(callsign):
    """True if a callsign looks like a private registration.

    The heuristic is deliberately conservative: when in doubt,
    treat the callsign as a tail number and skip resolution.
    The cost of a false positive is one airliner's route going
    unlooked-up; the cost of a false negative is burning credits
    (and a 7-day cache slot) on aircraft that have no published
    route at all. Airline callsigns are an ICAO designator plus
    a flight number (ASA123, DLH2AB, BAW117) and do not match
    these patterns.
    """
    if not callsign:
        return False
    cs = str(callsign).strip().upper()
    if not cs or len(cs) > 7 or " " in cs:
        return False
    if _US_TAIL.match(cs) or _LETTER_TAIL.match(cs) or _VH_TAIL.match(cs):
        return True
    if _JA_TAIL.match(cs) and any(ch.isdigit() for ch in cs):
        return True
    return False


# --- transport ---------------------------------------------------------

def _default_transport(method, url, headers, body=None):
    """urllib transport. Returns (status, headers, json_or_None).
    HTTP errors are returned, not raised; connection errors
    raise, and the resolver treats them as 'no data'."""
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


def _call_transport(transport, method, url, headers, body=None):
    """Call an injected transport. The documented signature is
    (method, url, headers); transports that also accept a body
    (the built-in one does, for the token POST) get it passed."""
    try:
        return transport(method, url, headers, body)
    except TypeError:
        return transport(method, url, headers)


# --- small JSON file caches ---------------------------------------------

def _read_json_file(path):
    try:
        with open(path) as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _write_json_file(path, data):
    try:
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        tmp = path + ".tmp"
        with open(tmp, "w") as f:
            json.dump(data, f)
        os.replace(tmp, path)
    except Exception:
        pass


def airport_ref(code):
    """Display record for an airport code: enriched from the
    built-in table when known, then from the generated place-name
    index (airport_index.py) for the far larger set of codes the
    table does not carry, and a bare code with None fields when
    neither knows it. A name is never invented for an unknown
    airport."""
    if not code:
        return None
    rec = airports.lookup(code)
    if rec is not None:
        return {"icao": rec["icao"], "iata": rec["iata"],
                "name": rec["name"], "city": rec["city"]}
    idx = airport_index.lookup(code)
    if idx is not None:
        return {"icao": idx["icao"] or str(code).strip().upper(),
                "iata": idx["iata"],
                "name": idx["name"],
                "city": airport_index.place_name(code)}
    return {"icao": str(code).strip().upper(), "iata": None,
            "name": None, "city": None}


# --- the resolver ---------------------------------------------------------

class RouteResolver:
    """Stateful resolver: token, credit balance, null cache and
    file caches all live here so a long-running poller asks each
    question once."""

    def __init__(self, cache_dir, transport=None):
        self.cache_dir = cache_dir
        self.transport = transport
        self._token = None            # {"access_token", "expires_at"}
        self._null_cache = {}         # key -> expiry epoch
        self._routes_gone = False     # /routes answered 404: removed
        self._history_forbidden = False  # flights answered 403: auth-only
        self.credits_remaining = self._load_credits()

    # -- config helpers --

    @staticmethod
    def _os_cfg(cfg):
        return ((cfg.get("feeds") or {}).get("opensky") or {})

    def _min_credits(self, cfg):
        val = self._os_cfg(cfg).get("min_credits_reserve",
                                    DEFAULT_MIN_CREDITS_RESERVE)
        return DEFAULT_MIN_CREDITS_RESERVE if val is None else val

    def _credits_blocked(self, cfg):
        """True when the known balance is at or under the reserve
        floor. An unknown balance never blocks."""
        return (self.credits_remaining is not None
                and self.credits_remaining < self._min_credits(cfg))

    # -- credits persistence --

    def _credits_path(self):
        return os.path.join(self.cache_dir, "credits.json")

    def _load_credits(self):
        data = _read_json_file(self._credits_path())
        val = data.get("remaining")
        return val if isinstance(val, (int, float)) else None

    def _note_credits(self, headers):
        if not headers:
            return
        for key, val in headers.items():
            if key.lower() == "x-rate-limit-remaining":
                try:
                    self.credits_remaining = int(float(val))
                except (TypeError, ValueError):
                    return
                _write_json_file(self._credits_path(), {
                    "remaining": self.credits_remaining,
                    "updated_at": time.time()})
                return

    # -- token --

    def _get_token(self, cfg, now):
        os_cfg = self._os_cfg(cfg)
        if os_cfg.get("mode") != "authenticated":
            return None
        client_id = env_value(os_cfg, "client_id_env")
        client_secret = env_value(os_cfg, "client_secret_env")
        if not client_id or not client_secret:
            return None   # configured but not provided: anonymous
        if self._token and \
                self._token["expires_at"] - TOKEN_EXPIRY_MARGIN_S > now:
            return self._token["access_token"]
        body = urllib.parse.urlencode({
            "grant_type": "client_credentials",
            "client_id": client_id,
            "client_secret": client_secret})
        try:
            status, _headers, obj = _call_transport(
                self.transport or _default_transport, "POST", TOKEN_URL,
                {"Content-Type": "application/x-www-form-urlencoded",
                 "User-Agent": USER_AGENT},
                body)
        except Exception:
            return None
        if status != 200 or not isinstance(obj, dict) \
                or not obj.get("access_token"):
            return None
        self._token = {
            "access_token": obj["access_token"],
            "expires_at": now + float(obj.get("expires_in", 1800)),
        }
        return self._token["access_token"]

    # -- HTTP --

    def _api_get(self, url, cfg, now):
        """GET an OpenSky API URL. Returns (status, obj); any
        transport failure becomes (None, None)."""
        headers = {"User-Agent": USER_AGENT,
                   "Accept": "application/json"}
        token = self._get_token(cfg, now)
        if token:
            headers["Authorization"] = "Bearer " + token
        try:
            status, resp_headers, obj = _call_transport(
                self.transport or _default_transport, "GET", url, headers)
        except Exception:
            return None, None
        self._note_credits(resp_headers)
        return status, obj

    # -- file caches --

    def _callsign_cache_get(self, callsign, now):
        path = os.path.join(self.cache_dir, "callsign_routes.json")
        entry = _read_json_file(path).get(callsign)
        if not entry:
            return None
        if now - entry.get("stored_at", 0) > CALLSIGN_CACHE_TTL_S:
            return None
        route = entry.get("route")
        return route if isinstance(route, dict) else None

    def _callsign_cache_put(self, callsign, route, now):
        path = os.path.join(self.cache_dir, "callsign_routes.json")
        data = _read_json_file(path)
        data[callsign] = {"route": route, "stored_at": now}
        _write_json_file(path, data)

    def _hex_flights_cached(self, hex_id, now):
        path = os.path.join(self.cache_dir, "hex_flights.json")
        entry = _read_json_file(path).get(hex_id)
        if not entry:
            return None
        if now - entry.get("stored_at", 0) > HEX_FLIGHT_CACHE_TTL_S:
            return None
        flights = entry.get("flights")
        return flights if isinstance(flights, list) else None

    def _hex_flights_put(self, hex_id, flights, now):
        path = os.path.join(self.cache_dir, "hex_flights.json")
        data = _read_json_file(path)
        data[hex_id] = {"flights": flights, "stored_at": now}
        _write_json_file(path, data)

    # -- null cache (in memory) --

    def _null_fresh(self, key, now):
        exp = self._null_cache.get(key)
        return exp is not None and exp > now

    def _null_put(self, key, now):
        self._null_cache[key] = now + NULL_CACHE_TTL_S

    # -- chain steps --

    def _routes_endpoint(self, callsign, cfg, now):
        """Step 3: GET /routes (free where it exists). Returns a
        route dict or None. OpenSky removed this endpoint (404,
        verified December 2026); the first 404 latches it off
        for the process lifetime."""
        if self._routes_gone:
            return None
        url = ROUTES_URL + "?callsign=" + urllib.parse.quote(callsign)
        status, obj = self._api_get(url, cfg, now)
        if status == 404:
            self._routes_gone = True
            return None
        if status != 200 or not isinstance(obj, dict):
            return None
        codes = [c for c in (obj.get("route") or []) if c]
        if not codes:
            return None
        return {"origin": airport_ref(codes[0]),
                "dest": airport_ref(codes[-1]) if len(codes) > 1 else None}

    def _fetch_hex_flights(self, hex_id, cfg, now):
        """Raw flight records for one airframe, from the 45 min
        file cache or the credit-costing endpoint."""
        cached = self._hex_flights_cached(hex_id, now)
        if cached is not None:
            return cached
        if self._history_forbidden or self._credits_blocked(cfg):
            return None
        begin = int(now - 2 * 24 * 3600)
        url = (FLIGHTS_AIRCRAFT_URL + "?icao24=" + urllib.parse.quote(hex_id)
               + "&begin=%d&end=%d" % (begin, int(now)))
        status, obj = self._api_get(url, cfg, now)
        if status == 403:
            # Flight history is authenticated-only (verified
            # December 2026). Do not keep asking anonymously.
            self._history_forbidden = True
            return None
        if status != 200 or not isinstance(obj, list):
            return None
        self._hex_flights_put(hex_id, obj, now)
        return obj

    @staticmethod
    def _estimate_distance_km(rec, code_key, dist_key, lat, lon):
        """How far the estimated airport is from the aircraft, in
        km, or None when it cannot be verified either from the
        built-in airport table or from the feed's own reported
        distance to the estimate."""
        code = rec.get(code_key)
        if not code:
            return None
        dist = airports.airport_distance_km(code, lat, lon)
        if dist is not None:
            return dist
        horiz_m = rec.get(dist_key)
        if isinstance(horiz_m, (int, float)):
            return horiz_m / 1000.0
        return None

    def _gate_passes(self, rec, lat, lon):
        """The acceptance gate: the flight's estimated departure
        OR arrival airport must be within ESTIMATE_GATE_KM of the
        aircraft's current position. An estimate that cannot be
        verified does not pass."""
        for code_key, dist_key in (
                ("estDepartureAirport", "estDepartureAirportHorizDistance"),
                ("estArrivalAirport", "estArrivalAirportHorizDistance")):
            dist = self._estimate_distance_km(rec, code_key, dist_key,
                                              lat, lon)
            if dist is not None and dist <= ESTIMATE_GATE_KM:
                return True
        return False

    def _hex_flight_route(self, hex_id, callsign, lat, lon, cfg, now):
        """Step 4: the most recent flight record for this airframe
        that passes the acceptance gate."""
        flights = self._fetch_hex_flights(hex_id, cfg, now)
        if not flights:
            return None
        ordered = sorted(flights,
                         key=lambda f: f.get("lastSeen") or 0,
                         reverse=True)
        for rec in ordered:
            rec_cs = (rec.get("callsign") or "").strip().upper()
            if callsign and rec_cs and rec_cs != callsign:
                # A record filed under a different callsign is a
                # different flight, even on the same airframe.
                continue
            if not self._gate_passes(rec, lat, lon):
                continue
            return {"origin": airport_ref(rec.get("estDepartureAirport")),
                    "dest": airport_ref(rec.get("estArrivalAirport"))}
        return None

    # -- public API --

    def resolve(self, callsign, hex_id, ac_lat, ac_lon, cfg, now=None):
        """Resolve a route. Always returns
        {"origin": <airport ref or None>, "dest": <...>};
        unknown is None, never a guess. Never raises."""
        now = time.time() if now is None else now
        cs = (callsign or "").strip().upper() or None
        hex_id = (hex_id or "").strip().lower() or None
        if cs and is_probable_tail(cs):
            return dict(UNKNOWN_ROUTE)
        key = cs or hex_id
        if key and self._null_fresh(key, now):
            return dict(UNKNOWN_ROUTE)
        if cs:
            hit = self._callsign_cache_get(cs, now)
            if hit is not None:
                return hit
        route = None
        if cs:
            route = self._routes_endpoint(cs, cfg, now)
        if route is None and hex_id:
            route = self._hex_flight_route(hex_id, cs, ac_lat, ac_lon,
                                           cfg, now)
        if route and (route.get("origin") or route.get("dest")):
            if cs:
                self._callsign_cache_put(cs, route, now)
            return route
        if key:
            self._null_put(key, now)
        return dict(UNKNOWN_ROUTE)

    def recent_flight(self, hex_id, cfg, now=None):
        """The most recent flight record for an airframe, for the
        flights_aircraft tool. Returns a summary dict or None.
        Origin/dest are OpenSky estimates and are labelled as
        such; no acceptance gate is applied here because the
        caller asked about the airframe's history, not about a
        live aircraft's route."""
        now = time.time() if now is None else now
        hex_id = (hex_id or "").strip().lower()
        if not hex_id:
            return None
        flights = self._fetch_hex_flights(hex_id, cfg, now)
        if not flights:
            return None
        rec = max(flights, key=lambda f: f.get("lastSeen") or 0)
        return {
            "hex": hex_id,
            "callsign": (rec.get("callsign") or "").strip() or None,
            "first_seen": rec.get("firstSeen"),
            "last_seen": rec.get("lastSeen"),
            "origin": airport_ref(rec.get("estDepartureAirport")),
            "dest": airport_ref(rec.get("estArrivalAirport")),
            "estimated": True,
        }


# --- module-level convenience API -------------------------------------

_resolvers = {}


def _shared_resolver(cache_dir, transport=None):
    key = os.path.abspath(cache_dir)
    resolver = _resolvers.get(key)
    if resolver is None:
        resolver = RouteResolver(cache_dir, transport=transport)
        _resolvers[key] = resolver
    elif transport is not None:
        resolver.transport = transport
    return resolver


def resolve_route(callsign, hex_id, ac_lat, ac_lon, cfg, cache_dir,
                  now=None, transport=None):
    """Resolve the route for one live aircraft. See RouteResolver.
    resolve for the contract. State (token, credits, caches) is
    shared per cache_dir across calls."""
    resolver = _shared_resolver(cache_dir, transport)
    return resolver.resolve(callsign, hex_id, ac_lat, ac_lon, cfg, now=now)


def recent_flight(hex_id, cfg, cache_dir, now=None, transport=None):
    """Most recent flight record for an airframe, or None."""
    resolver = _shared_resolver(cache_dir, transport)
    return resolver.recent_flight(hex_id, cfg, now=now)
