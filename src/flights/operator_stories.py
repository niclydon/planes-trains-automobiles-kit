#!/usr/bin/env python3
"""operator_stories.py - tier-2 operator pre-research dossiers.

Ported from the estate sky pipeline (Dec 2026), where the same
governance shipped first; see docs/narrative/2026-12-15-info-
panel-hires-themes-port.md.

Tier 2 of the blurb dossier (see flights/blurbs.py): research
about an operator's public story that goes beyond registry facts.
The research happens OFFLINE - a person or an agent with web
access does it in a research session, never inside the render
loop - and lands as a JSON data file the builder owns (copy
operator_stories.example.json to your data directory and make it
yours). This module is only the governed reader of that file:

  * A story is served ONLY for an entry whose status is
    "verified", whose every claim carries full provenance (source
    name, source URL, retrieved date, per-source status) plus a
    confidence, and whose research is not stale (researched date +
    stale_after_days, default 180 days from the file).
  * No solid source = no story. Entries researched and found thin,
    or not yet researched, are recorded with status "thin" /
    "absent" and a note saying why; story_for() returns None for
    them, exactly as it does for an unknown operator. Absent stays
    absent; nothing here invents a story to fill a panel.
  * Individual owners are NEVER served a story: story_for()
    returns None when individual=True, whatever the file says, and
    blurbs.build_dossier suppresses the story again for an
    individual dossier. Stories exist only for organisations with
    a genuinely public story.

The shipped operator_stories.example.json is EXAMPLE DATA: one
fictional worked-example operator showing the schema, with its
provenance pointing at example.org so nobody mistakes it for
research. Replace every entry with your own verified research
before serving stories from your file.

Inspection:

  python3 operator_stories.py --check path/to/operator_stories.json
"""
import datetime
import json
import os
import re
import sys

DEFAULT_STALE_AFTER_DAYS = 180

ENTRY_STATUSES = ("verified", "thin", "absent")
CONFIDENCES = ("high", "medium")
SOURCE_STATUSES = ("ok",)


def _norm(s):
    return re.sub(r"[^A-Z0-9]", "", (s or "").upper())


def load_stories(path):
    """The stories file at path as a dict. A missing or unreadable
    file is an empty file: every story absent, never an error."""
    try:
        with open(path) as f:
            data = json.load(f)
        if isinstance(data, dict):
            return data
    except Exception:
        pass
    return {"version": 1, "operators": {}}


def _parse_date(s):
    try:
        return datetime.date.fromisoformat(str(s))
    except (TypeError, ValueError):
        return None


def _entry_problems(key, entry):
    """Provenance/schema gate for one entry. A verified entry with
    any problem here is never served (story_for fails closed)."""
    problems = []
    if not isinstance(entry, dict):
        return ["%s: entry is not an object" % key]
    status = entry.get("status")
    if status not in ENTRY_STATUSES:
        problems.append("%s: status %r not one of %s"
                        % (key, status, ENTRY_STATUSES))
    match = entry.get("match") or {}
    if not (match.get("displays") or match.get("callsign_prefixes")):
        problems.append("%s: match has neither displays nor "
                        "callsign_prefixes" % key)
    if _parse_date(entry.get("researched")) is None:
        problems.append("%s: researched date missing/unparseable" % key)
    claims = entry.get("claims") or []
    if status == "verified":
        if not claims:
            problems.append("%s: verified entry has no claims" % key)
        for i, c in enumerate(claims):
            where = "%s claim %d" % (key, i)
            if not (c.get("text") or "").strip():
                problems.append(where + ": empty text")
            if c.get("status") != "verified":
                problems.append(where + ": claim status is not verified")
            if c.get("confidence") not in CONFIDENCES:
                problems.append(where + ": confidence %r not one of %s"
                                % (c.get("confidence"), CONFIDENCES))
            sources = c.get("sources") or []
            if not sources:
                problems.append(where + ": no sources (no solid source "
                                "= no story)")
            for j, s in enumerate(sources):
                sw = "%s source %d" % (where, j)
                if not (s.get("name") or "").strip():
                    problems.append(sw + ": missing source name")
                url = s.get("url") or ""
                if not (url.startswith("http://")
                        or url.startswith("https://")):
                    problems.append(sw + ": url missing or not http(s)")
                if _parse_date(s.get("retrieved")) is None:
                    problems.append(sw + ": retrieved date "
                                    "missing/unparseable")
                if s.get("status") not in SOURCE_STATUSES:
                    problems.append(sw + ": source status %r not one "
                                    "of %s" % (s.get("status"),
                                               SOURCE_STATUSES))
    else:
        # thin / absent: the honest record of an attempt, with the
        # reason on file. Verified claims must not ride along.
        if not (entry.get("note") or "").strip():
            problems.append("%s: %s entry carries no note saying why"
                            % (key, status))
        for i, c in enumerate(claims):
            if c.get("status") == "verified":
                problems.append("%s claim %d: verified claim inside a "
                                "%s entry would never be served; mark "
                                "the entry verified or drop the claim"
                                % (key, i, status))
    return problems


def validate_stories(data):
    """All provenance/schema problems in a stories dict, as a list
    of strings. Empty list = the file is clean."""
    problems = []
    ops = (data or {}).get("operators")
    if not isinstance(ops, dict):
        return ["operators: missing or not an object"]
    for key, entry in sorted(ops.items()):
        problems.extend(_entry_problems(key, entry))
    return problems


def is_stale(entry, today=None, data=None):
    """Stale = researched date + the entry's stale_after_days (or
    the file default) is in the past. An unparseable researched
    date is stale by definition: undated research is not served."""
    today = today or datetime.date.today()
    researched = _parse_date((entry or {}).get("researched"))
    if researched is None:
        return True
    after = (entry.get("stale_after_days")
             or (data or {}).get("stale_after_days")
             or DEFAULT_STALE_AFTER_DAYS)
    try:
        after = int(after)
    except (TypeError, ValueError):
        after = DEFAULT_STALE_AFTER_DAYS
    return today > researched + datetime.timedelta(days=after)


def _sentence(text):
    t = (text or "").strip()
    if t and t[-1] not in ".!?":
        t += "."
    return t


def story_for(display=None, callsign=None, individual=False,
              today=None, data=None, path=None):
    """The verified, fresh story for an operator, or None.

    Matches on the normalised operator display name first, then on
    the callsign prefix (an airline callsign prefix carries the
    operator even when the registry display is a trustee or a
    partner brand). Returns {operator_key, display, status,
    researched, claims: [{text, confidence, sources}], text} where
    text is the claims joined as sentences. None for: individual
    owners (hard rule), unknown operators, thin/absent entries,
    stale research, and any entry failing the provenance gate.

    data is a stories dict (tests inject it); path loads one from
    disk. With neither, there is no file and every story is absent.
    """
    if individual:
        return None
    if data is None:
        if not path:
            return None
        data = load_stories(path)
    ops = data.get("operators") or {}
    ndisp = _norm(display)
    cs = (callsign or "").strip().upper()
    hit = None
    for key, entry in ops.items():
        match = (entry or {}).get("match") or {}
        if ndisp and ndisp in [_norm(d)
                               for d in match.get("displays") or []]:
            hit = (key, entry)
            break
    if hit is None and cs:
        for key, entry in ops.items():
            match = (entry or {}).get("match") or {}
            if any(cs.startswith(p.upper())
                   for p in match.get("callsign_prefixes") or []):
                hit = (key, entry)
                break
    if hit is None:
        return None
    key, entry = hit
    if entry.get("status") != "verified":
        return None
    if _entry_problems(key, entry):
        return None  # fail closed on any provenance gap
    if is_stale(entry, today=today, data=data):
        return None
    claims = [{"text": _sentence(c["text"]),
               "confidence": c["confidence"],
               "sources": c["sources"]}
              for c in entry.get("claims") or []
              if c.get("status") == "verified"]
    if not claims:
        return None
    return {"operator_key": key,
            "display": entry.get("display") or display,
            "status": "verified",
            "researched": entry.get("researched"),
            "claims": claims,
            "text": " ".join(c["text"] for c in claims)}


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--check":
        problems = validate_stories(load_stories(sys.argv[2]))
        for p in problems:
            print("PROBLEM", p)
        print("operator stories: %s"
              % ("CLEAN" if not problems else "%d problem(s)"
                 % len(problems)))
        sys.exit(1 if problems else 0)
    print(__doc__)
    sys.exit(2)
