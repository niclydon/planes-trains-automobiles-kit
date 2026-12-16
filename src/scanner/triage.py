"""Deterministic triage over transcript segments.

Rules are regular expressions grouped by event kind. A segment that
matches one or more kinds produces one event per kind, carrying the
matched sentence as its excerpt plus any street addresses and unit
designators extracted from the segment. This is deliberately simple
and auditable: no model sits in the ingest path, so an event exists
(or not) for reasons an operator can read in this file.

Operators can add (or extend) kinds via the config's
triage.extra_rules mapping of kind -> [regex, ...].

The local_watch kind is the exception: a dedicated matcher (below)
driven by the config's triage.local_watch geography produces it,
because place names need ASR-variant matching and two-tier gating
that flat regex lists cannot express. Tier-1 places fire on any
mention; tier-2 places fire only with an incident context word in
the same segment.

The atc_* kinds, go_around and the clearance kinds belong to the
ATC source (docs/atc-source.md): events of those kinds also carry
the aviation language layer's structured fields (callsigns,
runway, altitude, heading, squawk, frequency change) in their
detail, extracted by scanner/atc.py.
"""

from __future__ import annotations

import re

from .atc import extract_callsigns, extract_phraseology, normalize_numbers

ATC_KINDS = frozenset({
    "atc_emergency", "go_around", "clearance_takeoff",
    "clearance_landing",
})

DEFAULT_RULES: dict[str, list[str]] = {
    "working_fire": [
        r"working fire",
        r"\b(second|third|fourth) alarm\b",
        r"\b\d+\s*alarm fire\b",
    ],
    "structure_fire": [
        r"structure fire",
        r"building fire",
        r"house fire",
        r"smoke showing",
        r"fire showing",
        r"flames showing",
        r"fully involved",
    ],
    "search": [
        r"search (for|and rescue)",
        r"missing (person|child|hiker|boater)",
        r"silver alert",
        r"\bk-?9 track\b",
        r"search is underway",
    ],
    "pursuit": [
        r"\bpursuit\b",
        r"vehicle chase",
        r"failure to stop",
        r"stop sticks",
        r"spike strip",
        r"foot bail",
    ],
    "medevac": [
        r"\bmedevac\b",
        r"\bmed ?flight\b",
        r"\blife ?flight\b",
        r"helicopter (requested|responding|en route)",
        r"landing zone",
        r"\blz (is )?(set up|ready|secure)\b",
    ],
    "rail_incident": [
        r"train (struck|hit|derailed)",
        r"\bderail(ment|ed|s)?\b",
        r"(crossing|grade crossing) (accident|incident|collision)",
        r"trespasser (struck|on the tracks|on the right of way)",
        r"rail (incident|emergency)",
        r"person (struck|hit) by (a |the )?train",
    ],
    # -- ATC source kinds (docs/atc-source.md) ----------------------
    "atc_emergency": [
        r"\bmayday\b",
        r"\bpan[ -]?pan\b",
        r"declar(e|es|ed|ing) an emergency",
        r"\bsquawk(ing)?\s*7700\b",
        r"\bsquawk(ing)?\s*7600\b",
        r"\bsquawk(ing)?\s*7500\b",
    ],
    "go_around": [
        r"\bgo around\b",
        r"\bgoing around\b",
        r"\bmissed approach\b",
    ],
    "clearance_takeoff": [
        r"cleared for takeoff",
    ],
    "clearance_landing": [
        r"cleared to land",
    ],
}

ADDRESS_RE = re.compile(
    r"\b\d{1,6}\s+(?:[A-Z][a-zA-Z]+\s+){0,3}?"
    r"(?:Street|St|Road|Rd|Avenue|Ave|Boulevard|Blvd|Drive|Dr|Lane|Ln|"
    r"Court|Ct|Place|Pl|Way|Highway|Hwy|Parkway|Pkwy|Square|Sq)\b")

UNIT_RE = re.compile(
    r"\b(?:Engine|E ngine|Ladder|Truck|Rescue|Ambulance|Squad|Car|"
    r"Medic|Tower|Quint|Battalion|Division)\s+\d{1,3}\b", re.IGNORECASE)


def _sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[.!?])\s+", text.strip())
    return [p for p in parts if p]


# -- Local keyword watch (config-driven) ---------------------------
#
# triage.local_watch in the config carries the geography:
#   {"tier1": [place, ...], "tier2": [place, ...],
#    "context_words": [word, ...]}
# A tier-1 place mentioned at all fires; a tier-2 place fires only
# when an incident context word appears in the same segment. This
# is a matcher, not extra_rules regexes, because ASR garbles names:
# each place compiles to a pattern built from the documented stem
# variants below plus street-suffix alternation, so "C Street"
# finds Sea Street and a garbled stem finds its canonical place,
# while a bare surname (with no street suffix) never matches.

LOCAL_WATCH_KIND = "local_watch"

STEM_VARIANTS: dict[str, list[str]] = {}


def set_stem_variants(table: dict[str, list[str]] | None) -> None:
    """Install the ASR stem-variant table from configuration.

    ASR mangles place names in deployment-specific ways (a
    harbour name heard as three other words, a neighbourhood
    heard as a surname). The variants are local knowledge, so
    the table ships EMPTY and a deployment supplies its own
    via scanner.triage.stem_variants in the config: canonical
    place name (lowercase) -> the mangled stems ASR produces
    for it. triage_text consults the installed table."""
    global STEM_VARIANTS
    STEM_VARIANTS = {str(k).lower(): [str(v).lower() for v in vs]
                     for k, vs in (table or {}).items()}

# Street suffixes: the full form or the standard abbreviation both
# count, and the suffix itself is required, so a bare stem (a
# surname, a neighbourhood name) never fires a street watch alone.
SUFFIX_VARIANTS: dict[str, list[str]] = {
    "street": ["street", "st"],
    "avenue": ["avenue", "ave"],
    "road": ["road", "rd"],
    "boulevard": ["boulevard", "blvd"],
    "parkway": ["parkway", "pkwy"],
    "drive": ["drive", "dr"],
}


def _place_pattern(place: str) -> re.Pattern:
    """Compile one configured place name to a matcher.

    Each word expands through STEM_VARIANTS; a trailing street
    suffix expands through SUFFIX_VARIANTS (and stays required).
    Multi-word names need every word, so "State Street" never
    matches a bare "State" and "Harbor Center" never matches a
    bare "Harbor".
    """
    words = place.lower().split()
    parts = []
    for i, word in enumerate(words):
        if i == len(words) - 1 and word in SUFFIX_VARIANTS:
            alts = SUFFIX_VARIANTS[word]
        else:
            alts = STEM_VARIANTS.get(word, [word])
        parts.append("(?:" + "|".join(re.escape(a) for a in alts) + ")")
    return re.compile(r"\b" + r"\s+".join(parts) + r"\b",
                      re.IGNORECASE)


def _context_pattern(words: list[str]) -> re.Pattern:
    """Compile context words with light plural tolerance.

    "injury" also matches "injuries" and "wires" also matches
    "wire": scanner speech inflects, and a context gate that
    misses a plural would silently drop real incidents.
    """
    forms = set()
    for word in words:
        w = word.lower()
        forms.add(w)
        if w.endswith("ies"):
            forms.add(w[:-3] + "y")
        elif w.endswith("y"):
            forms.add(w[:-1] + "ies")
        elif w.endswith("s"):
            forms.add(w[:-1])
        else:
            forms.add(w + "s")
    alts = sorted(forms, key=len, reverse=True)
    return re.compile(
        r"\b(?:" + "|".join(re.escape(a) for a in alts) + r")\b",
        re.IGNORECASE)


class LocalWatch:
    """Compiled triage.local_watch config: places, tiers, context."""

    def __init__(self, cfg: dict | None):
        cfg = cfg or {}
        self.tier1 = [(p, _place_pattern(p))
                      for p in cfg.get("tier1") or []]
        self.tier2 = [(p, _place_pattern(p))
                      for p in cfg.get("tier2") or []]
        words = [w for w in (cfg.get("context_words") or []) if w]
        self.context_re = _context_pattern(words) if words else None

    def __bool__(self):
        return bool(self.tier1 or self.tier2)

    def match(self, text: str) -> dict | None:
        """Best local-watch hit in a segment, or None.

        Tier 1 beats tier 2; within a tier the longest place name
        wins, so "West Harbor Street" is reported rather than
        the "Harbor Street" inside it, and "North Harbor High
        School" rather than "Harbor High School". A tier-2 hit
        with no context word in the segment is no hit at all.
        Returns {"sentence": ..., "detail": {...}} where detail
        carries the canonical place, its tier, the surface form
        matched, and (tier 2) the context word that gated it in.
        """
        sentences = _sentences(text) or [text]
        context = None
        if self.context_re is not None:
            cm = self.context_re.search(text)
            if cm is not None:
                context = cm.group(0).lower()
        for tier, places in ((1, self.tier1), (2, self.tier2)):
            best = None
            for place, pat in places:
                m = pat.search(text)
                if m and (best is None or len(place) > len(best[0])):
                    best = (place, pat, m)
            if best is None:
                continue
            if tier == 2 and context is None:
                return None
            place, pat, m = best
            sentence = next(
                (s for s in sentences if pat.search(s)), sentences[0])
            detail = {"place": place, "tier": tier,
                      "matched": m.group(0)}
            if tier == 2:
                detail["context"] = context
            return {"sentence": sentence, "detail": detail}
        return None


def triage_segment(text: str, extra_rules: dict | None = None,
                   local_watch: dict | None = None) -> list[dict]:
    """Return a list of event dicts for one transcript segment."""
    rules = {k: list(v) for k, v in DEFAULT_RULES.items()}
    for kind, patterns in (extra_rules or {}).items():
        rules.setdefault(kind, []).extend(patterns)
    compiled = {k: [re.compile(p, re.IGNORECASE) for p in pats]
                for k, pats in rules.items()}
    sentences = _sentences(text) or [text]
    addresses = sorted({m.group(0) for m in ADDRESS_RE.finditer(text)})
    units = sorted({m.group(0).title() for m in UNIT_RE.finditer(text)})
    # Aviation layer runs once per segment; only ATC-kind events
    # carry its fields, so public-safety events keep their shape.
    aviation = None
    events = []
    for kind, pats in compiled.items():
        matched_in = None
        for sent in sentences:
            # ATC rules also see the digit-normalised sentence, so a
            # squawk spoken as words ("seven seven zero zero") still
            # matches the digit-form patterns.
            hay = normalize_numbers(sent) if kind in ATC_KINDS else sent
            if any(p.search(hay) for p in pats):
                matched_in = sent
                break
        if matched_in is None:
            continue
        detail = {"addresses": addresses, "units": units}
        if kind in ATC_KINDS:
            if aviation is None:
                aviation = extract_phraseology(text)
                aviation["callsigns"] = [
                    c["callsign"] for c in extract_callsigns(text)]
            detail.update(aviation)
        events.append({
            "kind": kind,
            "excerpt": matched_in.strip()[:300],
            "detail": detail,
        })
    watch = LocalWatch(local_watch)
    if watch:
        hit = watch.match(text)
        if hit is not None:
            events.append({
                "kind": LOCAL_WATCH_KIND,
                "excerpt": hit["sentence"].strip()[:300],
                "detail": {"addresses": addresses, "units": units,
                           "local_watch": hit["detail"]},
            })
    return events
