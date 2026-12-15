#!/usr/bin/env python3
"""airport_index.py - airport code -> readable place name, for
route display.

Route data arrives as bare airport codes (ICAO or IATA) with no
names. The built-in table in `airports.py` covers the major
airports and carries the coordinates the route resolver's
sanity gate needs, but a real sky is full of smaller fields it
does not know. This module is the breadth layer behind it: a
generated index of some 28,000 codes distilled from the
OurAirports dataset (public domain), consulted only for display
names. It carries no coordinates and never feeds the resolver
gate; it answers one question, "what place is this code?"

Data: `airport_index.json` beside this module, built by
`scripts/build_airport_index.py` from the OurAirports
airports.csv. Lookup is local-file only; nothing here touches
the network at runtime.

Display form: the municipality (the place the airport serves)
is the name - "Boston", "Charlotte", "Seattle". When the
dataset carries no municipality, the airport name is used with
generic suffix words trimmed ("International", "Airport",
...), and only when trimming leaves something meaningful. A
code the index does not know returns None and callers show the
raw code unchanged: a name is never invented for an unknown
airport.
"""
import json
import os

BASE = os.path.dirname(os.path.abspath(__file__))
INDEX_PATH = os.path.join(BASE, "airport_index.json")

# Curated display overrides, deliberately a local decision: codes
# whose dataset municipality names a district or parish instead
# of the place everyone calls it. The mechanism ships empty; if
# your sky keeps showing a technically-true-but-wrong place,
# add the code here with the name people actually use, and note
# why in your build log. Example shape (not shipped):
#   {"XXXX": "Place Name"}
OVERRIDES = {}

# Generic words trimmed from the END of an airport name when the
# name has to serve as the place (no municipality on record).
SUFFIX_WORDS = {
    "international", "intl", "airport", "regional", "municipal",
    "memorial", "field", "airfield", "county", "national",
}

_cache = {"mtime": None, "codes": {}}


def _load():
    try:
        mtime = os.path.getmtime(INDEX_PATH)
    except OSError:
        return {}
    if _cache["mtime"] != mtime:
        try:
            with open(INDEX_PATH, encoding="utf-8") as f:
                payload = json.load(f)
            _cache["codes"] = payload.get("airports") or {}
            _cache["mtime"] = mtime
        except Exception:
            return _cache["codes"]
    return _cache["codes"]


def lookup(code):
    """Index record for an ICAO or IATA code, or None.

    Returns {"name", "municipality", "icao", "iata"} with empty
    strings for fields the dataset does not carry. Unknown codes
    return None: callers show the bare code rather than an
    invented name.
    """
    if not code or not isinstance(code, str):
        return None
    code = code.strip().upper()
    if not code:
        return None
    rec = _load().get(code)
    if not rec:
        return None
    name, muni, icao, iata = (list(rec) + [None, None, None, None])[:4]
    return {"name": name, "municipality": muni,
            "icao": icao or None, "iata": iata or None}


def _from_name(name):
    """Airport name -> place name, trimming generic suffix words.
    Returns None when trimming would leave nothing meaningful."""
    words = (name or "").split()
    while words and words[-1].strip(".,").lower() in SUFFIX_WORDS:
        words.pop()
    out = " ".join(words).strip(" ,-/")
    # A bare generic remainder ("International") is not a place.
    if len(out) < 3:
        return None
    return out


def place_name(code):
    """Readable place name for an ICAO/IATA airport code, or None
    when the code is unknown (callers then show the raw code)."""
    if not code or not isinstance(code, str):
        return None
    code = code.strip().upper()
    if not code:
        return None
    if code in OVERRIDES:
        return OVERRIDES[code]
    rec = lookup(code)
    if not rec:
        return None
    if rec["municipality"]:
        return rec["municipality"]
    return _from_name(rec["name"])
