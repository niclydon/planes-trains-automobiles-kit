#!/usr/bin/env python3
"""enrich.py - who is that aircraft? Operator identity for the sky.

A tail number on a map is a fact; a name is a story. This module
resolves a registration to a human display name and a short role
tag (MEDEVAC, POLICE, TOUR, ...), using, in order:

  1. Your curated operators file (default data/operators.json;
     copy src/flights/operators.example.json and make it yours):
     an exact tail entry wins over everything, then
     registrant-name patterns.
  2. A local index of the FAA aircraft registry (built by
     src/flights/build_faa_index.py from the FAA's free
     releasable database): the registrant name, cleaned of
     corporate suffixes. US-only, because that is the registry
     that publishes this; other countries' aircraft fall through
     to step 3.
  3. The operator string the ADS-B feed itself carried for the
     airframe, when it carried one.

US military hexes (the AE block) get a generic military label:
the block is public knowledge, and no specific unit is claimed.

Returns None when nothing is known. A role is only ever
returned when a curated pattern or the hex block supplies one;
a bare registry name never acquires an invented role. FAA
placeholder rows ("REGISTRATION PENDING", "SALE REPORTED", ...)
carry no identity and resolve to None.
"""
import json
import os
import re
import sqlite3

_SUFFIXES = (" INC", " LLC", " CORP", " CO", " LTD", " LP", " LLP",
             " DBA", " INC.", " CORP.")

_PLACEHOLDERS = ("REGISTRATION PENDING", "SALE REPORTED",
                 "CERTIFICATE IN PROCESS", "NONE", "N/A")


def clean_name(name, individual=False):
    """A registrant name with corporate suffixes stripped.

    The FAA stores individuals as "LAST FIRST MIDDLE"; for them
    the name is presented as-is in title case rather than
    guessing at a first/last reorder the data does not support.
    """
    n = (name or "").strip().upper()
    changed = True
    while changed:
        changed = False
        for suf in _SUFFIXES:
            if n.endswith(suf):
                n = n[: -len(suf)].strip().rstrip(",")
                changed = True
    n = re.sub(r"\s+", " ", n).strip()
    if individual:
        return n.title()
    return n


class Enricher:
    """Stateful enricher: the operators file is loaded once and
    the registry index is opened read-only on first use. Either
    file may be absent; the enricher degrades to whatever the
    remaining sources know, down to None."""

    def __init__(self, operators_path=None, db_path=None):
        self.operators_path = operators_path
        self.db_path = db_path
        self._ops = None
        self._con = False     # False = not attempted, None = absent

    # -- sources --

    def _load_ops(self):
        if self._ops is None:
            try:
                with open(self.operators_path) as f:
                    self._ops = json.load(f)
            except Exception:
                self._ops = {"by_tail": {}, "patterns": []}
        return self._ops

    def _db(self):
        if self._con is False:
            self._con = None
            if self.db_path and os.path.exists(self.db_path):
                try:
                    self._con = sqlite3.connect(
                        "file:%s?mode=ro" % self.db_path, uri=True)
                except Exception:
                    self._con = None
        return self._con

    def registry_row(self, nnumber):
        """The registry index row for one N-number, or None."""
        con = self._db()
        if con is None or not nnumber:
            return None
        row = con.execute(
            "SELECT name, mfr, model, type_acft, year, type_reg "
            "FROM aircraft WHERE nnumber = ?", (nnumber,)).fetchone()
        if row is None:
            return None
        return {"name": row[0], "mfr": row[1], "model": row[2],
                "type_acft": row[3], "year": row[4], "type_reg": row[5]}

    # -- resolution --

    def enrich(self, registration=None, callsign=None, hexid=None,
               own_op=None):
        """-> {"display": str, "role": str|None, "source": str}
        or None. Sources: "operators" (curated tail), "pattern"
        (curated name pattern), "hexblock", "registry", "ownop".
        """
        ops = self._load_ops()
        tail = None
        for cand in (registration, callsign):
            c = (cand or "").strip().upper()
            if len(c) > 1 and c[0] == "N" and c[1].isdigit():
                tail = c
                break

        if tail and tail in ops.get("by_tail", {}):
            e = ops["by_tail"][tail]
            return {"display": e["display"], "role": e.get("role"),
                    "source": "operators"}

        if hexid and hexid.lower().startswith("ae"):
            return {"display": "US MILITARY", "role": "MILITARY",
                    "source": "hexblock"}

        row = self.registry_row(tail) if tail else None
        raw_name = (row or {}).get("name") or own_op
        if not raw_name:
            return None
        uname = raw_name.upper()
        for pat in ops.get("patterns", []):
            if pat["match"] in uname:
                disp = pat.get("display") or clean_name(raw_name)
                return {"display": disp, "role": pat.get("role"),
                        "source": "pattern"}
        disp = clean_name(
            raw_name,
            individual=bool(row and row.get("type_reg") == "1"))
        if disp.upper() in _PLACEHOLDERS:
            return None  # FAA placeholder rows carry no identity
        return {"display": disp, "role": None,
                "source": "registry" if row else "ownop"}


def load_enricher(cfg, data_dir):
    """Build the Enricher the config asks for, or None when
    enrichment is disabled. File names in the enrichment block
    are relative to the data directory."""
    ecfg = cfg.get("enrichment") or {}
    if not ecfg.get("enabled", True):
        return None
    ops_name = ecfg.get("operators_file", "operators.json")
    db_name = ecfg.get("faa_index", "faa_index.db")
    return Enricher(
        operators_path=os.path.join(data_dir, ops_name) if ops_name
        else None,
        db_path=os.path.join(data_dir, db_name) if db_name else None)


if __name__ == "__main__":
    import sys
    enricher = Enricher(
        operators_path=os.environ.get("OVERHEAD_OPERATORS"),
        db_path=os.environ.get("OVERHEAD_FAA_INDEX"))
    for t in sys.argv[1:]:
        print(t, enricher.enrich(registration=t))
