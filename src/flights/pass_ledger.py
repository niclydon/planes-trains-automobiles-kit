#!/usr/bin/env python3
"""pass_ledger.py - the pass ledger: one record per closed visit.

A "pass" is one aircraft's visit to your sector: it enters, it
is tracked for a while, it leaves. Whoever closes passes (your
poller, a tracker of your own) appends one JSON object per pass
to a JSONL ledger file; this module is the read/write contract
for that file, and flights/pass_analysis.py builds the day
summary and the alert-path familiarity scoring on top of it.

Ledger record fields (all optional except hex and the epochs;
readers ignore fields they do not know):

    hex             Mode S hex code of the airframe
    registration    tail number when known
    callsigns       callsigns heard during the pass
    operator_display, type_desc   identity at close, when known
    start_epoch, end_epoch        the visit's span (end = close)
    min_dist_km     closest approach to home during the pass

The interface is deliberately a file, not a service: the ledger
is append-only, human-inspectable, and survives every other
piece being rewritten. load_passes caches incrementally - the
file only grows, so a re-read after an append parses only the
appended bytes; a partial final line (a writer caught
mid-append) is left unconsumed and picked up on the next read,
and a file that shrank is re-parsed from the start.

Stdlib only, like the rest of the flights layer.
"""
import json
import os
import time

SECONDS_PER_DAY = 86400.0

_load_cache = {}


def _iso(epoch):
    if epoch is None:
        return None
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(epoch))


def load_passes(path):
    """All ledger records at `path`, oldest first.

    A missing file is an empty ledger, never an error."""
    if not path:
        return []
    try:
        st = os.stat(path)
    except OSError:
        return []
    hit = _load_cache.get(path)
    if hit and hit[0] == st.st_size and hit[1] == st.st_mtime_ns:
        return hit[2]
    records = []
    offset = 0
    if hit and st.st_size > hit[0]:
        records = list(hit[2])
        offset = hit[0]
    try:
        with open(path, "rb") as f:
            f.seek(offset)
            chunk = f.read()
    except OSError:
        return records
    last_nl = chunk.rfind(b"\n")
    consumed = last_nl + 1 if last_nl >= 0 else 0
    for line in chunk[:consumed].decode("utf-8", "replace").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            records.append(json.loads(line))
        except Exception:
            continue
    _load_cache[path] = (offset + consumed, st.st_mtime_ns, records)
    return records


def append_pass(record, path):
    """Append one ledger record. Returns False (and writes
    nothing) when a record with the same hex and start epoch is
    already in the file: the append is idempotent across
    restarts and crash windows. The dedupe key deliberately
    omits end_epoch: a pass closed, reopened by a restart inside
    the prune horizon, and closed again carries a LATER end, and
    keying on the end would write the same visit twice."""
    if not path:
        return False
    key = (record.get("hex"), record.get("start_epoch"))
    for rec in load_passes(path):
        if (rec.get("hex"), rec.get("start_epoch")) == key:
            return False
    with open(path, "a") as f:
        f.write(json.dumps(record, sort_keys=True) + "\n")
    return True


def _matches(rec, identifier):
    """A ledger record matches an identifier given as a hex code
    or a registration, case-insensitively."""
    if not identifier:
        return False
    ident = str(identifier).strip().lower()
    if not ident:
        return False
    if (rec.get("hex") or "").lower() == ident:
        return True
    reg = (rec.get("registration") or "").strip().lower()
    return bool(reg) and reg == ident


def passes_for(identifier, days=30, now=None, path=None):
    """Closed passes for one tail (registration or hex) whose
    end falls in the last `days`, oldest first."""
    now = time.time() if now is None else now
    cutoff = now - days * SECONDS_PER_DAY
    out = [r for r in load_passes(path)
           if _matches(r, identifier)
           and (r.get("end_epoch") or 0) >= cutoff]
    out.sort(key=lambda r: r.get("start_epoch") or 0)
    return out


def ledger_stats(hexid=None, registration=None, days=30, now=None,
                 path=None):
    """(closed passes in the last `days`, most recent closed
    pass end epoch ever, closest prior approach km in the
    window, ISO date of that closest approach) for an aircraft
    matched by hex or by registration.

    The closest approach is the minimum min_dist_km among the
    SAME windowed passes the count covers, and its date is the
    YYYY-MM-DD (UTC) of that pass's end. A windowed pass with a
    missing or non-numeric min_dist_km counts toward the count
    but is excluded from the closest claim; when no windowed
    pass carries a distance, the closest fields are
    (None, None)."""
    now = time.time() if now is None else now
    cutoff = now - days * SECONDS_PER_DAY
    count = 0
    last_end = None
    closest_km = None
    closest_date = None
    for rec in load_passes(path):
        if not (_matches(rec, hexid) or _matches(rec, registration)):
            continue
        end = rec.get("end_epoch")
        if end is None:
            continue
        if last_end is None or end > last_end:
            last_end = end
        if end >= cutoff:
            count += 1
            dist = rec.get("min_dist_km")
            if isinstance(dist, bool) \
                    or not isinstance(dist, (int, float)):
                continue
            dist = float(dist)
            if closest_km is None or dist < closest_km:
                closest_km = dist
                epoch = end if isinstance(end, (int, float)) \
                    else rec.get("start_epoch")
                if isinstance(epoch, (int, float)):
                    closest_date = _iso(epoch)[:10]
                else:
                    iso = rec.get("end_iso") or rec.get("start_iso")
                    closest_date = str(iso)[:10] if iso else None
    return count, last_end, closest_km, closest_date
