#!/usr/bin/env python3
"""build_airport_index.py - distill the OurAirports airports.csv
into the slim lookup index the kit ships as
src/flights/airport_index.json.

Source: OurAirports (https://ourairports.com/data/), public
domain. With no argument the script downloads airports.csv from
the dataset's canonical URL; pass a local CSV path to build
from a file you already have.

Output: src/flights/airport_index.json, written via a tmp file
+ atomic replace, as {"meta": {...}, "airports": {CODE:
[name, municipality, icao, iata], ...}}.

Keys are the ICAO code (the dataset's icao_code, falling back
to the ident when the ident IS the ICAO code, as it is outside
the US) and the IATA code. ICAO keys are written first and win
collisions: route sources speak ICAO first, and a 3-letter IATA
code that happens to equal another field's code must not shadow
it. Only rows carrying at least one of the two codes are kept;
display-form rules (municipality first, trimmed airport name as
fallback) live in src/flights/airport_index.py, not here, so
they stay testable code.
"""
import csv
import io
import json
import os
import sys
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
OUT_PATH = os.path.join(HERE, "..", "src", "flights",
                        "airport_index.json")
SOURCE_URL = ("https://davidmegginson.github.io/ourairports-data/"
              "airports.csv")

# Sanity floor: the full dataset runs ~86k rows; a truncated or
# wrong-file download must never replace a good index.
MIN_ROWS = 50000
# Spot checks: major codes any correct build must contain. If
# one of these vanishes from the source, the build is wrong,
# not the world.
SPOT_CHECKS = ("KSEA", "KBOS", "KJFK")


def _read_csv_text(source):
    if source and os.path.exists(source):
        with open(source, encoding="utf-8") as f:
            return f.read()
    url = source or SOURCE_URL
    req = urllib.request.Request(
        url, headers={"User-Agent": "Mozilla/5.0 (airport-index build)"})
    with urllib.request.urlopen(req, timeout=120) as resp:
        return resp.read().decode("utf-8")


def build(source=None):
    text = _read_csv_text(source)
    rows = list(csv.DictReader(io.StringIO(text)))
    if len(rows) < MIN_ROWS:
        raise SystemExit("airports.csv has %d rows (< %d); refusing "
                         "to build" % (len(rows), MIN_ROWS))
    airports = {}
    iata_later = []
    for r in rows:
        name = (r.get("name") or "").strip()
        if not name:
            continue
        muni = (r.get("municipality") or "").strip()
        icao = (r.get("icao_code") or "").strip().upper()
        ident = (r.get("ident") or "").strip().upper()
        # Outside the US the ident is the ICAO code even when the
        # icao_code column is empty; in the US the ident is the FAA
        # id (K + local for coded fields, bare local otherwise), and
        # icao_code carries the real key.
        if not icao and len(ident) == 4 and ident.isalpha() \
                and not ident.startswith(("K", "P")):
            icao = ident
        iata = (r.get("iata_code") or "").strip().upper()
        rec = [name, muni, icao, iata]
        if icao:
            airports.setdefault(icao, rec)
        if iata:
            iata_later.append((iata, rec))
    for code, rec in iata_later:
        airports.setdefault(code, rec)
    for code in SPOT_CHECKS:
        if code not in airports:
            raise SystemExit("spot check failed: %s missing from the "
                             "built index" % code)
    payload = {
        "meta": {
            "source": "OurAirports airports.csv (public domain)",
            "source_url": SOURCE_URL,
            "built_at": time.strftime("%Y-%m-%dT%H:%M:%SZ",
                                      time.gmtime()),
            "rows_in_csv": len(rows),
            "codes_indexed": len(airports),
        },
        "airports": airports,
    }
    tmp = OUT_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, sort_keys=True,
                  separators=(",", ":"))
    os.replace(tmp, OUT_PATH)
    print("airport_index.json: %d codes from %d csv rows"
          % (len(airports), len(rows)))


if __name__ == "__main__":
    build(sys.argv[1] if len(sys.argv) > 1 else None)
