#!/usr/bin/env python3
"""build_faa_index.py - build the local FAA registry index.

The FAA publishes its whole aircraft registry as a free
download (the "releasable aircraft database": MASTER.txt, one
row per N-number, plus ACFTREF.txt, the manufacturer/model code
table). This script turns those two files into one small
sqlite index the enrichment layer (flights/enrich.py) can query
by tail number: registrant name, manufacturer, model, aircraft
type, year, registrant type.

    python3 -m flights.build_faa_index --master MASTER.txt \
        --acftref ACFTREF.txt --out data/faa_index.db

scripts/refresh_faa_registry.sh downloads the current release
and runs this for you; the registry changes slowly, so a weekly
refresh is plenty. The index is written via a temp file and an
atomic replace: a failed build never leaves a half-written
index behind, and enrichment reads the previous one meanwhile.
"""
import argparse
import csv
import os
import sqlite3
import sys

csv.field_size_limit(sys.maxsize)


def build(master_path, acftref_path, out_path):
    """Build the index; returns the number of aircraft rows."""
    # ACFTREF: CODE -> (MFR, MODEL, TYPE-ACFT)
    ref = {}
    with open(acftref_path, newline="", encoding="utf-8-sig",
              errors="replace") as f:
        for row in csv.DictReader(f):
            code = (row.get("CODE") or "").strip()
            if code:
                ref[code] = (
                    (row.get("MFR") or "").strip(),
                    (row.get("MODEL") or "").strip(),
                    (row.get("TYPE-ACFT") or "").strip(),
                )

    tmp = out_path + ".tmp"
    if os.path.exists(tmp):
        os.remove(tmp)
    con = sqlite3.connect(tmp)
    con.execute(
        "CREATE TABLE aircraft (nnumber TEXT PRIMARY KEY, name TEXT, "
        "mfr TEXT, model TEXT, type_acft TEXT, year TEXT, type_reg TEXT)"
    )
    n = 0
    with open(master_path, newline="", encoding="utf-8-sig",
              errors="replace") as f:
        for row in csv.DictReader(f):
            nn = (row.get("N-NUMBER") or "").strip()
            if not nn:
                continue
            mfr, model, tac = ref.get(
                (row.get("MFR MDL CODE") or "").strip(), ("", "", ""))
            con.execute(
                "INSERT OR REPLACE INTO aircraft VALUES (?,?,?,?,?,?,?)",
                (
                    "N" + nn,
                    (row.get("NAME") or "").strip(),
                    mfr,
                    model,
                    (row.get("TYPE AIRCRAFT") or "").strip() or tac,
                    (row.get("YEAR MFR") or "").strip(),
                    (row.get("TYPE REGISTRANT") or "").strip(),
                ),
            )
            n += 1
    con.commit()
    con.execute("CREATE INDEX idx_name ON aircraft(name)")
    con.commit()
    con.close()
    os.replace(tmp, out_path)
    return n


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Build the FAA registry index for enrichment")
    parser.add_argument("--master", required=True,
                        help="path to MASTER.txt from the FAA release")
    parser.add_argument("--acftref", required=True,
                        help="path to ACFTREF.txt from the FAA release")
    parser.add_argument("--out", required=True,
                        help="output sqlite path (e.g. data/faa_index.db)")
    args = parser.parse_args(argv)
    n = build(args.master, args.acftref, args.out)
    print("indexed %d aircraft -> %s (%.1f MB)" % (
        n, args.out, os.path.getsize(args.out) / 1e6))
    return 0


if __name__ == "__main__":
    sys.exit(main())
