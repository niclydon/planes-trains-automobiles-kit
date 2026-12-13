#!/usr/bin/env python3
"""adsb.py - ADS-B position feed adapters.

One job: ask a position feed "what is flying near this point"
and return a list of normalized aircraft dicts:

    {hex, callsign, lat, lon, altitude_ft, heading_deg,
     ground_speed_kt, registration, type_code, description,
     category, seen_s}

Honesty rules baked in here:

  - altitude_ft is None when the feed says the aircraft is on
    the ground or reports no altitude. It is never estimated.
  - Aircraft without a position are dropped, not placed at a
    guessed one.
  - A failed fetch is reported in the returned status dict,
    never disguised as an empty sky.

Providers (feeds.adsb.provider in config):

  adsb.fi         GET {base}/api/0/lat/{lat}/lon/{lon}/dist/{nm}
  airplanes.live  GET {base}/v2/point/{lat}/{lon}/{nm}
  adsb.lol        GET {base}/v2/lat/{lat}/lon/{lon}/dist/{nm}
  local           GET {base}   (your own readsb/dump1090 JSON)

The three community feeds share the readsb JSON shape. They are
free for personal use; their terms ask for at most one request
per second, which the module-level throttle enforces across all
callers in the process.
"""
import json
import threading
import time
import urllib.error
import urllib.request

USER_AGENT = "Overhead/1.0 (personal home flight display)"
HTTP_TIMEOUT_S = 10
MIN_REQUEST_INTERVAL_S = 1.0   # community feeds: max 1 req/second

DEFAULT_BASE_URLS = {
    "adsb.fi": "https://opendata.adsb.fi",
    "airplanes.live": "https://api.airplanes.live",
    "adsb.lol": "https://api.adsb.lol",
    "local": None,   # must come from config: it is your own receiver
}


class FeedError(Exception):
    """A position feed could not be read. The message is written
    for the display's feed-status line, so keep it plain."""


# --- rate limiting -------------------------------------------------

_throttle_lock = threading.Lock()
_last_request_at = [0.0]


def _throttle():
    """Block until at least MIN_REQUEST_INTERVAL_S has passed
    since the previous request from this process."""
    with _throttle_lock:
        now = time.time()
        wait = _last_request_at[0] + MIN_REQUEST_INTERVAL_S - now
        if wait > 0:
            time.sleep(wait)
        _last_request_at[0] = time.time()


# --- normalization ---------------------------------------------------

def normalize_aircraft(raw):
    """Normalize one readsb-shaped aircraft entry, or return
    None if it has no usable position."""
    if not isinstance(raw, dict):
        return None
    hex_id = (raw.get("hex") or "").strip().lower()
    lat, lon = raw.get("lat"), raw.get("lon")
    if not hex_id or lat is None or lon is None:
        return None
    alt = raw.get("alt_baro")
    if isinstance(alt, (int, float)):
        altitude_ft = int(round(alt))
    else:
        # "ground", missing, or anything unexpected: no altitude
        # is reported, and none is invented.
        altitude_ft = None
    callsign = (raw.get("flight") or "").strip() or None
    seen = raw.get("seen_pos", raw.get("seen"))
    return {
        "hex": hex_id,
        "callsign": callsign,
        "lat": float(lat),
        "lon": float(lon),
        "altitude_ft": altitude_ft,
        "heading_deg": (float(raw["track"])
                        if raw.get("track") is not None else None),
        "ground_speed_kt": (float(raw["gs"])
                            if raw.get("gs") is not None else None),
        "registration": (raw.get("r") or "").strip() or None,
        # The operator string the feed itself carried for this
        # airframe, when it carried one (readsb "ownOp"). Kept
        # raw: flights/enrich.py decides what it is worth.
        "own_op": (raw.get("ownOp") or "").strip() or None,
        "type_code": (raw.get("t") or "").strip().upper() or None,
        "description": (raw.get("desc") or "").strip() or None,
        "category": (raw.get("category") or "").strip() or None,
        "seen_s": float(seen) if seen is not None else None,
    }


def normalize_payload(payload):
    """Normalize a whole response body.

    The readsb-style feeds (adsb.fi, adsb.lol) put the list under
    the key "ac"; airplanes.live and a local readsb aircraft.json
    use "aircraft". Accept both - verified live against adsb.lol
    and adsb.fi response shapes in December 2026.
    """
    out = []
    raws = (payload or {}).get("aircraft")
    if raws is None:
        raws = (payload or {}).get("ac")
    for raw in raws or []:
        ac = normalize_aircraft(raw)
        if ac is not None:
            out.append(ac)
    return out


# --- fetching --------------------------------------------------------

def provider_url(provider, base_url, lat, lon, radius_nm):
    base = (base_url or DEFAULT_BASE_URLS.get(provider) or "").rstrip("/")
    if not base:
        raise FeedError(
            "ADS-B provider %r needs feeds.adsb.base_url in config"
            % provider)
    if provider == "adsb.fi":
        return "%s/api/0/lat/%s/lon/%s/dist/%s" % (base, lat, lon, radius_nm)
    if provider == "airplanes.live":
        return "%s/v2/point/%s/%s/%s" % (base, lat, lon, radius_nm)
    if provider == "adsb.lol":
        return "%s/v2/lat/%s/lon/%s/dist/%s" % (base, lat, lon, radius_nm)
    if provider == "local":
        return base   # the base URL is the full JSON endpoint
    raise FeedError("unknown ADS-B provider %r (expected one of: %s)"
                    % (provider, ", ".join(sorted(DEFAULT_BASE_URLS))))


def _get_json(url):
    _throttle()
    req = urllib.request.Request(
        url, headers={"User-Agent": USER_AGENT,
                      "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=HTTP_TIMEOUT_S) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        raise FeedError("ADS-B feed returned HTTP %s" % e.code)
    except urllib.error.URLError as e:
        raise FeedError("ADS-B feed unreachable: %s" % e.reason)
    except (ValueError, UnicodeDecodeError):
        raise FeedError("ADS-B feed returned unparseable JSON")


def fetch_aircraft(cfg, lat, lon, radius_nm):
    """Fetch and normalize aircraft near (lat, lon).

    Returns (aircraft_list, status) where status is
    {provider, ok, error, fetched_at}. Feed problems are reported
    through status (ok False, error set, empty list); this
    function does not raise for them, so the poller can always
    write an honest state file.
    """
    adsb_cfg = ((cfg.get("feeds") or {}).get("adsb") or {})
    provider = adsb_cfg.get("provider") or "adsb.fi"
    status = {"provider": provider, "ok": False, "error": None,
              "fetched_at": time.time()}
    try:
        url = provider_url(provider, adsb_cfg.get("base_url"),
                           lat, lon, radius_nm)
        payload = _get_json(url)
        aircraft = normalize_payload(payload)
    except FeedError as e:
        status["error"] = str(e)
        return [], status
    except Exception as e:  # defensive: the poller must not die
        status["error"] = "unexpected feed error: %s" % e
        return [], status
    status["ok"] = True
    return aircraft, status
