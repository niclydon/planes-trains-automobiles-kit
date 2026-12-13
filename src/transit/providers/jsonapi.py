#!/usr/bin/env python3
"""jsonapi.py - a JSON:API transit provider.

Reference implementation: the MBTA v3 API (api-v3.mbta.com),
which is the JSON:API style several agencies expose: resources
with type/id/attributes/relationships, related resources sideloaded
under `included`, and filter[...] query parameters. Any agency
speaking the same dialect works by pointing transit.base_url at
it; no agency-specific ids live in this file.

Endpoints used:
    GET {base}/predictions?filter[stop]={id}&include=trip,vehicle
        &sort=departure_time
    GET {base}/vehicles?filter[route]={csv}
    GET {base}/shapes?filter[route]={id}
    GET {base}/stops?id={csv}

Realtime vs scheduled: prediction feeds in this dialect blend
live predictions with pure schedule rows. A row is treated as
realtime when it carries a vehicle association or a live status
string; otherwise the time is the schedule showing through, and
the departure is flagged realtime=False (with the time carried
in `scheduled`) so the display can render it differently. This
is a heuristic, stated here rather than hidden: check your
agency's feed if the distinction matters to you.

Authentication: many agencies are keyless at low request rates.
When transit.api_key_env names an environment variable that has
a value, it is sent in the header named by
transit.api_key_header. The key itself never appears in config.
"""
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))
from common.config import env_value  # noqa: E402
from common.geo import decode_polyline  # noqa: E402
from transit.providers.base import Provider, ProviderError, make_departure  # noqa: E402

TIMEOUT_S = 15


def parse_iso(value):
    """ISO-8601 timestamp -> epoch seconds, or None."""
    if not value:
        return None
    try:
        return datetime.fromisoformat(
            str(value).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def _rel_id(resource, name):
    """Id of a to-one relationship, or None."""
    rel = (resource.get("relationships") or {}).get(name) or {}
    data = rel.get("data")
    if isinstance(data, dict):
        return data.get("id")
    return None


class JsonApiProvider(Provider):
    name = "jsonapi"

    def __init__(self, transit_cfg):
        self.cfg = transit_cfg or {}
        base = self.cfg.get("base_url")
        if not base:
            raise ProviderError(
                "transit.base_url is required for the jsonapi provider")
        self.base = base.rstrip("/")
        self.configured_routes = list(self.cfg.get("routes") or [])

    # -- HTTP ------------------------------------------------------

    def _headers(self):
        headers = {"Accept": "application/vnd.api+json"}
        key = env_value(self.cfg, "api_key_env")
        if key:
            header = self.cfg.get("api_key_header") or "x-api-key"
            headers[header] = key
        return headers

    def _get(self, path, params):
        qs = urllib.parse.urlencode(params)
        url = "%s%s?%s" % (self.base, path, qs)
        req = urllib.request.Request(url, headers=self._headers())
        try:
            with urllib.request.urlopen(req, timeout=TIMEOUT_S) as resp:
                raw = resp.read().decode("utf-8")
        except urllib.error.HTTPError as e:
            raise ProviderError(
                "GET %s failed: HTTP %s" % (path, e.code)) from e
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            raise ProviderError("GET %s failed: %s" % (path, e)) from e
        try:
            return json.loads(raw)
        except ValueError as e:
            raise ProviderError(
                "GET %s returned invalid JSON" % path) from e

    # -- departures -------------------------------------------------

    def departures(self, stop_id, route_ids=None):
        payload = self._get("/predictions", {
            "filter[stop]": stop_id,
            "include": "trip,vehicle",
            "sort": "departure_time",
        })
        deps = self.parse_predictions(payload)
        if route_ids:
            wanted = set(route_ids)
            deps = [d for d in deps if d["route"] in wanted]
        deps.sort(key=lambda d: d["predicted"])
        return deps

    def parse_predictions(self, payload):
        """Parse a JSON:API predictions payload into departures.

        Kept separate from the HTTP call so it can be unit-tested
        against a canned payload and reused by anyone debugging a
        feed with a saved response.
        """
        included = {}
        for res in payload.get("included") or []:
            included[(res.get("type"), res.get("id"))] = res
        out = []
        for res in payload.get("data") or []:
            if res.get("type") != "prediction":
                continue
            attrs = res.get("attributes") or {}
            when = parse_iso(attrs.get("departure_time"))
            if when is None:
                when = parse_iso(attrs.get("arrival_time"))
            trip_id = _rel_id(res, "trip")
            trip = included.get(("trip", trip_id)) or {}
            trip_attrs = trip.get("attributes") or {}
            status = attrs.get("status")
            vehicle_id = _rel_id(res, "vehicle")
            # Realtime rows carry a vehicle or a live status; a
            # bare row is the schedule showing through (see the
            # module docstring for the heuristic and its limits).
            realtime = bool(vehicle_id or status)
            rel = attrs.get("schedule_relationship")
            if rel == "CANCELLED" and not status:
                status = "Cancelled"
            dep = make_departure(
                route=_rel_id(res, "route"),
                direction_id=attrs.get("direction_id",
                                       trip_attrs.get("direction_id")),
                headsign=trip_attrs.get("headsign"),
                scheduled=None if realtime else when,
                predicted=when if realtime else None,
                status=status,
                trip_id=trip_id,
            )
            if dep is not None:
                out.append(dep)
        return out

    # -- vehicles ----------------------------------------------------

    def vehicles(self, route_ids=None):
        routes = list(route_ids) if route_ids else self.configured_routes
        params = {}
        if routes:
            params["filter[route]"] = ",".join(routes)
        payload = self._get("/vehicles", params)
        out = []
        for res in payload.get("data") or []:
            if res.get("type") != "vehicle":
                continue
            attrs = res.get("attributes") or {}
            lat, lon = attrs.get("latitude"), attrs.get("longitude")
            if lat is None or lon is None:
                continue  # no position reported: never guess one
            out.append({
                "id": res.get("id"),
                "route": _rel_id(res, "route"),
                "lat": float(lat),
                "lon": float(lon),
                "bearing": attrs.get("bearing"),
                "label": attrs.get("label"),
                "updated_at": parse_iso(attrs.get("updated_at")),
            })
        return out

    # -- shapes ------------------------------------------------------

    def shapes(self, route_id):
        payload = self._get("/shapes", {"filter[route]": route_id})
        out = []
        for res in payload.get("data") or []:
            if res.get("type") != "shape":
                continue
            polyline = (res.get("attributes") or {}).get("polyline")
            if polyline:
                pts = decode_polyline(polyline)
                if len(pts) >= 2:
                    out.append(pts)
        return out

    # -- stops --------------------------------------------------------

    def stops_info(self, ids):
        ids = list(ids)
        if not ids:
            return []
        payload = self._get("/stops", {"id": ",".join(ids)})
        out = []
        for res in payload.get("data") or []:
            if res.get("type") != "stop":
                continue
            attrs = res.get("attributes") or {}
            lat, lon = attrs.get("latitude"), attrs.get("longitude")
            if lat is None or lon is None:
                continue
            out.append({
                "id": res.get("id"),
                "name": attrs.get("name"),
                "lat": float(lat),
                "lon": float(lon),
            })
        return out
