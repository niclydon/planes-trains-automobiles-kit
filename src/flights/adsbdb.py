#!/usr/bin/env python3
"""adsbdb.py - routes from the adsbdb callsign database.

adsbdb.com is a free, keyless community database of callsign ->
flightroute mappings (the schedule-shaped answer: which airports
this flight number serves). It sits second in the chain (see
flights/routes.py), behind FR24's live observation and ahead of
OpenSky's credit-costing lookup, because it costs nothing but is
a schedule table: it can name a different leg than the one being
flown when a flight number serves several, which is exactly the
failure FR24-first ordering avoids.

Only airline-shaped callsigns are asked (an ICAO designator plus
digits); anything else is a cheap local miss, never a request.
Returns ICAO airport codes (or None); flights/routes.py turns
codes into display records.
"""
import json
import urllib.error
import urllib.request

ADSBDB_URL = "https://api.adsbdb.com/v0/callsign/"
USER_AGENT = "Overhead/1.0 (personal home flight display)"
HTTP_TIMEOUT_S = 8


def _default_transport(method, url, headers, body=None):
    """urllib transport, same contract as flights/opensky.py."""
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


def is_airline_callsign(callsign):
    """True for an ICAO designator + flight number shape
    (ASA123, DLH2AB): the only callsigns a schedule database can
    know. Tail numbers and tactical callsigns are not asked."""
    cs = (callsign or "").strip().upper()
    return (len(cs) >= 4 and cs[:3].isalpha()
            and any(ch.isdigit() for ch in cs[3:]))


def parse_flightroute(payload):
    """An adsbdb callsign response -> (origin_icao, dest_icao),
    either of which may be None."""
    fr = ((payload or {}).get("response") or {}).get("flightroute") or {}
    o = (fr.get("origin") or {}).get("icao_code")
    d = (fr.get("destination") or {}).get("icao_code")
    return o, d


def resolve_callsign(callsign, transport=None):
    """(origin_icao, dest_icao) for a callsign, or (None, None)
    on any miss or failure. Never raises."""
    cs = (callsign or "").strip().upper()
    if not is_airline_callsign(cs):
        return None, None
    try:
        status, _h, payload = (transport or _default_transport)(
            "GET", ADSBDB_URL + cs,
            {"User-Agent": USER_AGENT, "Accept": "application/json"})
    except Exception:
        return None, None
    if status != 200 or not isinstance(payload, dict):
        return None, None
    return parse_flightroute(payload)
