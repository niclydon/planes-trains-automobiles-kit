#!/usr/bin/env python3
"""blurbs.py - grounded info-panel blurbs for the sky map.

Ported from the estate sky pipeline (Dec 2026), where the panel
shipped first; see docs/narrative/2026-12-15-info-panel-hires-
themes-port.md.

Builds a dossier per cool aircraft (the alerting set: state
"alerts" merged onto state "aircraft", the same selection
display/cards.py makes) from facts only, and composes a natural
2-3 sentence blurb strictly from that dossier:

  tier 0  your curated operators file + the local FAA registry
          index (via flights/enrich.py: display name, role,
          registry row), resolved by the poller into the state
          row's operator_display / operator_role
  tier 1  the state row itself (type, route, altitude, speed,
          heading, cool reasons), the caller's track aggregates
          (first/last seen this pass, closest approach), and an
          optional pass-ledger lookup (appearances in the last
          30 days)
  tier 2  operator pre-research, done OFFLINE and cached in a
          stories file (see flights/operator_stories.py): verified
          claims about an operator's public story, each carrying
          provenance. The loader serves a story only when it is
          verified, fully provenanced, and fresh; the render path
          never makes a web call. Story claims enter the blurb
          exactly like registry facts: through the dossier and
          fact_lines(), so the polish validator still gates them,
          and the deterministic draft is complete and correct with
          no story at all.

Privacy rule (hard): when the FAA registry row marks the
registrant as an individual (type_reg "1") and no operator/role
is curated, the dossier marks the aircraft individual and the
blurb talks only about the airplane and its observed behaviour.
The owner's name never enters the blurb or the stat line. This
needs the registry row: pass registry_lookup (the Enricher's
registry_row) to build_payload so the rule can fire; without a
registry the dossier can only trust the state row.

Generation is deterministic by design, and the deterministic
composer is the default and the guarantee: it can never invent a
fact. On top of it sits an OPTIONAL LLM polish layer: a local
chat-completions endpoint you configure (display.polish in the
config; disabled by default, and the kit ships no endpoint) may
rewrite the draft for flow, using only the dossier fact list, and
the hard deterministic validator in this module checks the
rewrite before it is used - every number (with its unit context),
name, and role word must be supported by the facts or the draft,
and the individual-owner privacy rule still applies. Any
violation, timeout, or model error falls back to the draft,
unchanged. Polish results should be cached by fact-list hash
(facts_hash()) by the caller, so a steady state makes no model
calls; the estate deployment wraps this with bounded retry,
load-aware deferral, and a circuit breaker, which are deployment
machinery and deliberately not in this module.
"""
import hashlib
import json
import re
import time
import urllib.request

from flights import operator_stories

POLISH_MAX_WORDS = 70
SPOTLIGHT_ROTATE_S = 40

ROLE_PHRASE = {
    "MEDEVAC": "medical evacuation work",
    "POLICE": "law enforcement patrol work",
    "TOUR": "sightseeing tour flying",
    "FLIGHT TRAINING": "flight training",
    "CHARTER": "charter flying",
    "MILITARY": "military flying",
    "CARGO": "cargo work",
}


def _pick(key, options):
    """Stable per-aircraft choice so sentence shapes vary by
    aircraft but never change between frames for the same one."""
    h = int(hashlib.md5(key.encode("utf-8")).hexdigest(), 16)
    return options[h % len(options)]


def _fmt_ft(v):
    return format(int(v), ",") + " ft"


def _airport_code(airport):
    """Display code for a route airport dict: IATA when known,
    else the ICAO with a leading K dropped for CONUS codes."""
    if not airport:
        return None
    code = airport.get("iata") or airport.get("icao")
    if not code:
        return None
    code = str(code).upper()
    return code[1:] if code.startswith("K") and len(code) == 4 else code


def reason_phrase(reason):
    """A prose phrase for one AlertTracker reason string
    ("widebody", "helicopter", "within 2 km", "below 3000 ft"),
    or None for a reason the composer does not phrase."""
    r = (reason or "").strip().lower()
    if r == "helicopter":
        return "a helicopter in the sector"
    if r == "widebody":
        return "a widebody"
    if r.startswith("within"):
        return "passing %s of home" % r
    if r.startswith("below"):
        return "passing low (%s)" % r
    return None


def build_dossier(aircraft, track=None, registry=None, enriched=None,
                  ledger=None, story=None):
    """Assemble the fact list for one aircraft. Pure: callers
    inject the registry row and enrich result (tests do;
    build_payload resolves them). The optional ledger dict
    carries pass-ledger facts: appearances_30d (closed ledger
    passes in the last 30 days PLUS the pass in progress, so a
    first-ever sighting reads 1) and last_seen_before. The
    optional story dict is a tier-2 dossier from
    operator_stories.py (already provenance-gated and
    freshness-checked by its loader); it is suppressed here,
    again, for an individual dossier, so no caller can leak a
    story onto a private owner."""
    route = aircraft.get("route") or {}
    tail = aircraft.get("registration") or aircraft.get("callsign")
    role = aircraft.get("operator_role") or (enriched or {}).get("role")
    display = (aircraft.get("operator_display")
               or (enriched or {}).get("display"))
    type_reg = (registry or {}).get("type_reg")
    individual = bool(type_reg == "1" and not role)
    if individual:
        display = None  # the person's name is not panel material
    track = track or {}
    first = track.get("first_seen")
    last = track.get("last_seen")
    in_sector_min = None
    if first and last and last >= first:
        in_sector_min = max(0, int(round((last - first) / 60.0)))
    dossier = {
        "tail": tail,
        "callsign": aircraft.get("callsign"),
        "hex": aircraft.get("hex"),
        "type": aircraft.get("type_code") or aircraft.get("type"),
        "type_desc": aircraft.get("type_desc"),
        "registry_mfr_model": (
            ((registry or {}).get("mfr", "") + " "
             + (registry or {}).get("model", "")).strip() or None),
        "year": (registry or {}).get("year"),
        "operator_display": display,
        "operator_role": role,
        "individual": individual,
        "origin": _airport_code(route.get("origin")),
        "destination": _airport_code(route.get("dest")),
        "alt_ft": aircraft.get("altitude_ft"),
        "distance_km": aircraft.get("dist_km"),
        "speed_kt": aircraft.get("ground_speed_kt"),
        "heading_deg": aircraft.get("heading_deg"),
        "cool_reasons": aircraft.get("cool_reasons") or [],
        "is_helicopter": bool(aircraft.get("is_helicopter")),
        "in_sector_min": in_sector_min,
        "closest_approach_km": track.get("min_dist_km"),
        "appearances_30d": (ledger or {}).get("appearances_30d"),
        "last_seen_before": (ledger or {}).get("last_seen_before"),
        "operator_story": None,
        "operator_story_text": None,
        "tiers": ["state", "tracks"] + (["registry"] if registry else [])
                 + (["operators"] if enriched else [])
                 + (["operator_stories"] if story and not individual
                    else []),
    }
    if story and not individual:
        # Tier 2, governed like every other fact: the full story
        # rides the dossier for provenance, and the blurb sentence
        # is the FIRST verified claim (the headline fact); the
        # remaining claims still enter fact_lines() below, so the
        # polish layer may use them, but the deterministic draft
        # stays tight.
        dossier["operator_story"] = story
        claims = story.get("claims") or []
        text = story.get("text") if len(claims) <= 1 else None
        if not text and claims:
            text = claims[0].get("text")
        if text:
            text = text.strip()
            if text and text[-1] not in ".!?":
                text += "."
        dossier["operator_story_text"] = text or None
    return dossier


def stat_line(dossier):
    """One plainly labelled line from the monitor's own memory."""
    bits = []
    mins = dossier.get("in_sector_min")
    if mins is None:
        bits.append("IN SECTOR: JUST PICKED UP")
    elif mins <= 0:
        bits.append("IN SECTOR: UNDER A MINUTE THIS PASS")
    else:
        bits.append("IN SECTOR %d MIN THIS PASS" % mins)
    ca = dossier.get("closest_approach_km")
    if ca is not None:
        bits.append("CLOSEST %.1f KM" % ca)
    return " · ".join(bits)


def compose_blurb(d):
    """2-3 sentences, dossier facts only. Thin dossier, short blurb."""
    key = d.get("tail") or d.get("hex") or "?"
    plane = d.get("type_desc") or d.get("registry_mfr_model") \
        or d.get("type") or "aircraft"
    # tidy FAA type descriptions: manufacturer words shout in all
    # caps ("CESSNA 172R Cutlass RG"); title-case long all-caps
    # words and leave model codes exactly as registered
    plane = " ".join(
        w.title() if (w.isalpha() and w.isupper() and len(w) >= 4) else w
        for w in str(plane).split())
    sents = []
    op = d.get("operator_display")
    role = d.get("operator_role")
    if d.get("individual"):
        sents.append(_pick(key + "i", [
            "This %s is privately flown, and it is the airplane, not "
            "the owner, that earns it a place on the map." % plane,
            "A privately flown %s, showing here for what the airplane "
            "itself is doing in the sector." % plane,
        ]))
    elif op and role and role in ROLE_PHRASE:
        sents.append(_pick(key + "i", [
            "%s flies this %s on %s." % (
                op.title() if op.isupper() else op,
                plane, ROLE_PHRASE[role]),
            "This %s belongs to %s, whose work here is %s."
            % (plane, op.title() if op.isupper() else op,
               ROLE_PHRASE[role]),
        ]))
    elif op:
        sents.append(_pick(key + "i", [
            "%s operates this %s." % (
                op.title() if op.isupper() else op, plane),
            "This %s flies for %s." % (
                plane, op.title() if op.isupper() else op),
        ]))
    else:
        sents.append(_pick(key + "i", [
            "This %s is in the sector now, with no operator the "
            "registry names for it." % plane,
            "An unidentified-operator %s, tracked here on what it is "
            "doing rather than who flies it." % plane,
        ]))
    # behaviour / route sentence
    bits = []
    o, dst = d.get("origin"), d.get("destination")
    if o and dst:
        bits.append("flying %s to %s" % (o, dst))
    elif o:
        bits.append("out of %s" % o)
    if d.get("alt_ft") is not None and d.get("distance_km") is not None:
        bits.append("at %s and %.0f km from home" % (
            _fmt_ft(d["alt_ft"]), d["distance_km"]))
    reasons = [reason_phrase(r) for r in d.get("cool_reasons") or []]
    reasons = [r for r in reasons if r]
    if bits:
        s = "It is " + ", ".join(bits)
        if reasons:
            s += " - " + reasons[0]
        sents.append(s + ".")
    elif reasons:
        sents.append("It earns its place here as %s." % reasons[0])
    # tier-2 story sentence: the operator's verified public story,
    # verbatim from the dossier. Never for an individual.
    if d.get("operator_story_text") and not d.get("individual"):
        sents.append(d["operator_story_text"])
    # track-memory sentence, only when there is something to say
    mins = d.get("in_sector_min")
    ca = d.get("closest_approach_km")
    if mins and mins >= 2:
        s = "The monitor has held it for %d minutes this pass" % mins
        if ca is not None:
            s += ", closest approach %.1f km" % ca
        sents.append(s + ".")
    elif ca is not None and d.get("distance_km") is not None \
            and ca < d["distance_km"] - 1.0:
        sents.append("Its closest approach this pass was %.1f km." % ca)
    # ledger-memory sentence: only a repeat visitor earns one. The
    # count includes the pass in progress, so 2 means the ledger
    # holds at least one earlier closed pass for this tail.
    apps = d.get("appearances_30d") or 0
    if apps >= 2:
        sents.append("The monitor has logged this tail on %d passes "
                     "in the last 30 days." % apps)
    # at most 3 sentences without the ledger sentence; it may add
    # a 4th, and a tier-2 story sentence may add a 5th
    return " ".join(sents[:5] if d.get("operator_story_text")
                    else sents[:4])


# --- polish: fact list, validator, model call -----------------------

# Words that carry no facts and may legitimately appear (or start
# a sentence) in a rewrite without being in the draft or fact list.
_POLISH_STOPWORDS = {
    "the", "a", "an", "it", "its", "this", "that", "there", "here",
    "now", "today", "currently", "meanwhile", "also", "and", "but",
    "in", "on", "at", "for", "with", "as", "of", "to", "from", "by",
    "is", "are", "was", "were", "has", "have", "had", "one", "two",
    "three", "aircraft", "plane", "sector", "home", "map", "sky",
    "southern", "flight", "work", "while", "over", "under", "near",
    "just", "again", "out", "into", "about", "around",
}

# Common sentence-opener words: capitalised by grammar, carrying
# no facts of their own.
_SENTENCE_OPENERS = {
    "operated", "operating", "flying", "passing", "cruising",
    "climbing", "descending", "heading", "tracked", "seen",
    "featured", "registered", "built", "based", "owned", "flown",
    "serving", "running", "making", "watch", "keep", "look",
}

# Distinctive words per role phrase: a rewrite that uses another
# role's words is claiming another role's work.
_ROLE_WORDS = {
    "MEDEVAC": {"medical", "evacuation", "medevac"},
    "POLICE": {"law", "enforcement", "patrol", "police"},
    "TOUR": {"sightseeing", "tour"},
    "FLIGHT TRAINING": {"training", "school"},
    "CHARTER": {"charter"},
    "MILITARY": {"military"},
    "CARGO": {"cargo", "freight"},
}


def fact_lines(d):
    """The dossier as a plain fact list: the only material the
    polish model may use, and the validator's ground truth."""
    lines = []
    tail = d.get("tail")
    if tail:
        lines.append("Registration: %s" % tail)
    plane = d.get("type_desc") or d.get("registry_mfr_model") \
        or d.get("type")
    if plane:
        lines.append("Aircraft: %s" % plane)
    if d.get("type"):
        lines.append("Type code: %s" % d["type"])
    if d.get("registry_mfr_model"):
        lines.append("Registry model: %s" % d["registry_mfr_model"])
    if d.get("year"):
        lines.append("Year built: %s" % d["year"])
    if d.get("individual"):
        lines.append("Privately flown (owner not named)")
    elif d.get("operator_display"):
        lines.append("Operator: %s" % d["operator_display"])
    if d.get("operator_role"):
        role = d["operator_role"]
        lines.append("Role: %s (%s)" % (role, ROLE_PHRASE.get(role, role)))
    if d.get("operator_story") and not d.get("individual"):
        for c in (d["operator_story"].get("claims") or []):
            if c.get("text"):
                lines.append("Operator story: %s" % c["text"])
    o, dst = d.get("origin"), d.get("destination")
    if o and dst:
        lines.append("Route: %s to %s" % (o, dst))
    elif o:
        lines.append("Departed: %s" % o)
    if d.get("alt_ft") is not None:
        lines.append("Altitude: %s" % _fmt_ft(d["alt_ft"]))
    if d.get("distance_km") is not None:
        lines.append("Distance from home: %.1f km" % d["distance_km"])
    if d.get("speed_kt") is not None:
        lines.append("Speed: %.0f kt" % d["speed_kt"])
    if d.get("heading_deg") is not None:
        lines.append("Heading: %.0f degrees" % d["heading_deg"])
    reasons = [reason_phrase(r) for r in d.get("cool_reasons") or []]
    reasons = [r for r in reasons if r]
    if reasons:
        lines.append("Featured because: " + "; ".join(reasons))
    if d.get("in_sector_min"):
        lines.append("In sector this pass: %d minutes" % d["in_sector_min"])
    if d.get("closest_approach_km") is not None:
        lines.append("Closest approach this pass: %.1f km"
                     % d["closest_approach_km"])
    if d.get("appearances_30d"):
        lines.append("Appearances: %d passes in the last 30 days "
                     "(including this pass)" % d["appearances_30d"])
    return lines


def facts_hash(d):
    """Stable hash of the fact list a blurb is built from. Polish
    runs only when this changes; a steady state makes no calls.

    Computed over a QUANTIZED projection: the raw dossier carries
    live position fields (altitude to the foot, distance to 10 m)
    that change on essentially every poll, so hashing the dossier
    verbatim would make any cache unhittable. Buckets are coarse
    enough to hit in level flight and fine enough that a cached
    polish's numbers stay honest: altitude 250 ft, distance /
    closest approach 0.5 km, speed 10 kt, in-sector time 2 min.
    Heading is excluded."""
    stable = dict(d)
    if stable.get("alt_ft") is not None:
        stable["alt_ft"] = int(stable["alt_ft"] // 250 * 250)
    for k in ("distance_km", "closest_approach_km"):
        if stable.get(k) is not None:
            stable[k] = int(stable[k] * 2) / 2.0
    if stable.get("speed_kt") is not None:
        stable["speed_kt"] = int(stable["speed_kt"] // 10 * 10)
    if stable.get("in_sector_min"):
        stable["in_sector_min"] = int(stable["in_sector_min"] // 2 * 2)
    stable.pop("heading_deg", None)
    raw = json.dumps(stable, sort_keys=True, default=str)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def _numbers(text):
    out = set()
    for m in re.findall(r"\d[\d,]*\.?\d*", text or ""):
        try:
            out.add(float(m.replace(",", "")))
        except ValueError:
            pass
    return out


def _num_contexts(text):
    """Every number occurrence as a (value, unit-or-None) pair: the
    unit is the recognised unit word immediately following the
    number, else None. A number is only supported in the context
    the facts actually gave it."""
    out = set()
    for m in re.finditer(
            r"(\d[\d,]*\.?\d*)\s*(ft|km|kt|mins?|minutes?|degrees?|°)?",
            (text or "").lower()):
        try:
            v = float(m.group(1).replace(",", ""))
        except ValueError:
            continue
        u = m.group(2)
        if u:
            u = "min" if u.startswith("min") else u
        out.add((v, u))
    return out


def _tokens(text):
    return [t.strip("'’-") for t in
            re.findall(r"[A-Za-z][A-Za-z'’-]*", text or "")]


def _sentence_count(text):
    # protect decimal points (9.5 km) from reading as sentence ends
    t = re.sub(r"(\d)\.(\d)", r"\1\2", text or "")
    return len([s for s in re.split(r"[.!?]+", t) if s.strip()])


def validate_polish(polished, draft, dossier, forbidden_names=None,
                    max_words=POLISH_MAX_WORDS):
    """Hard gate for a polished blurb. Deterministic; no model
    judgment. Returns (ok, reason)."""
    if not polished or not polished.strip():
        return False, "empty"
    polished = polished.strip()
    if polished[-1] not in ".!?":
        return False, "truncated (no terminal punctuation)"
    words = polished.split()
    if len(words) > max_words:
        return False, "too long (%d words)" % len(words)
    if len(words) > len((draft or "").split()) + 25:
        return False, "much longer than draft"
    ds, ps = _sentence_count(draft), _sentence_count(polished)
    if ps < max(1, ds - 1) or ps > ds + 1:
        return False, "sentence count %d vs draft %d" % (ps, ds)
    allowed_text = (draft or "") + "\n" + "\n".join(fact_lines(dossier))
    allowed_numbers = _numbers(allowed_text)
    for n in _numbers(polished):
        if n not in allowed_numbers:
            return False, "unsupported number %s" % n
    # Numbers are checked WITH their unit context, not as a bare
    # set: a bare-set check certifies any allowed number attached
    # to any claim ("built in 3000" passes when 3,000 ft was a
    # fact). Every polished number occurrence must appear in the
    # draft/facts with the same following unit (or the same
    # absence of one).
    allowed_ctx = _num_contexts(allowed_text)
    for ctx in _num_contexts(polished):
        if ctx not in allowed_ctx:
            return False, "unsupported number in context %s" % (ctx,)
    allowed_tokens = {t.lower() for t in _tokens(allowed_text)}
    for tok in _tokens(polished):
        low = tok.lower()
        for name in (forbidden_names or []):
            # Tokens under 3 chars are not name evidence: a middle
            # initial "A" otherwise matches the article "a" in
            # every sentence and disables polish for exactly the
            # owners the rule protects.
            if len(low) >= 3 and low in _tokens(name.lower()):
                return False, "forbidden name %s" % tok
        if low in allowed_tokens or low in _POLISH_STOPWORDS:
            continue
        # The supported-token check applies at ANY case: inspecting
        # only capitalised tokens would let an invented name
        # written lowercase pass unchecked. Forgive a common
        # opener word, or a plain word form of a supported token
        # (Operated -> operator). Anything else of length >= 4
        # reads as a name or claim the facts never gave.
        if low in _SENTENCE_OPENERS:
            continue
        if any(low[:5] == a[:5] and len(low) >= 5
               for a in allowed_tokens):
            continue
        if len(low) >= 4 or tok[:1].isupper() \
                or (len(tok) >= 2 and tok.isupper()):
            return False, "unsupported name %s" % tok
    # Role words are checked as whole TOKENS: a substring search
    # lets hyphenated or otherwise punctuated claims through
    # ("police-led charter work").
    pol_tokens = {t.lower() for t in _tokens(polished)}
    role = dossier.get("operator_role")
    for other, words_set in _ROLE_WORDS.items():
        if other == role:
            continue
        for w in words_set:
            if w in pol_tokens and w not in allowed_text.lower():
                return False, "other role's word %s" % w
    return True, "ok"


def _http_post_fn(endpoint, model, timeout_s):
    """The default polish transport: one chat completion against
    the configured endpoint. Raises on any failure; the caller
    treats every raise as a fallback to the draft."""
    def post(messages):
        body = json.dumps({
            "model": model,
            "messages": messages,
            "temperature": 0.3,
            "max_tokens": 140,
        }).encode("utf-8")
        req = urllib.request.Request(
            endpoint, data=body,
            headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=timeout_s) as r:
            data = json.load(r)
        return data["choices"][0]["message"]["content"]
    return post


def polish_blurb(dossier, draft, post_fn=None, forbidden_names=None,
                 max_words=POLISH_MAX_WORDS):
    """One polish attempt. Returns (text, status, reason): status
    "polished" only when the model answered AND the validator
    passed; every other outcome returns the draft unchanged with
    status "draft-fallback" (or "draft" when no post_fn was
    supplied at all, i.e. polish is not configured)."""
    if post_fn is None:
        return draft, "draft", "polish not configured"
    facts = "\n".join(fact_lines(dossier))
    messages = [
        {"role": "system", "content":
         "Rewrite the draft blurb for flow, using ONLY the facts "
         "listed. Do not add, change, or drop any fact, number, "
         "name, or role. Keep it to %d words or fewer and end "
         "with a full stop." % max_words},
        {"role": "user", "content":
         "Facts:\n%s\n\nDraft:\n%s" % (facts, draft)},
    ]
    try:
        text = post_fn(messages)
    except Exception as e:
        return draft, "draft-fallback", "model error: %s" % e
    if not text or not str(text).strip():
        return draft, "draft-fallback", "empty response"
    ok, reason = validate_polish(str(text), draft, dossier,
                                 forbidden_names=forbidden_names,
                                 max_words=max_words)
    if not ok:
        return draft, "draft-fallback", "validator: " + reason
    return str(text).strip(), "polished", "ok"


# --- the cool set, the payload, the spotlight ------------------------

def rank_key(a):
    """Spotlight order: closest-pass first, then helicopter,
    widebody, low, then closest first. Lower sorts earlier."""
    reasons = a.get("cool_reasons") or []
    within = 0 if any(r.startswith("within") for r in reasons) else 1
    below = 0 if any(r.startswith("below") for r in reasons) else 1
    return (
        within,
        0 if "helicopter" in reasons else 1,
        0 if "widebody" in reasons else 1,
        below,
        a.get("dist_km") if a.get("dist_km") is not None else 999,
    )


def ordered_cool(state):
    """The cool aircraft in spotlight order: the state's alerting
    set (alerts merged onto aircraft, as display/cards.py does)."""
    alerts = (state or {}).get("alerts") or []
    by_hex = {(a.get("hex") or "").lower(): a
              for a in (state or {}).get("aircraft") or []}
    cool = []
    for al in alerts:
        ac = by_hex.get((al.get("hex") or "").lower())
        if ac is None:
            continue
        merged = dict(ac)
        merged["cool_reasons"] = al.get("reasons") or []
        cool.append(merged)
    return sorted(cool, key=rank_key)


def build_payload(state, registry_lookup=None, story_data=None,
                  stories_path=None, ledger_lookup=None, tracks=None,
                  polish_cfg=None, post_fn=None, now=None):
    """Blurbs for the state's cool set, as a payload dict:
    {"generated_at", "order": [hex...], "by_hex": {hex:
    {"dossier", "blurb", "stat_line", "polish_status"}}}.

    registry_lookup(tail) -> an FAA registry row dict or None
    (flights/enrich.py's Enricher.registry_row fits). story_data /
    stories_path feed operator_stories.story_for.
    ledger_lookup(tail) -> {"appearances_30d", "last_seen_before"}
    or None. tracks maps hex -> {"first_seen", "last_seen",
    "min_dist_km"} epochs/km. polish_cfg, when it carries
    enabled + endpoint + model, turns the polish layer on with
    the default HTTP transport; post_fn overrides the transport
    (tests inject it). Every lookup is optional and every failure
    degrades to a thinner dossier, never an exception."""
    now = time.time() if now is None else now
    order, by_hex = [], {}
    for ac in ordered_cool(state):
        tail = ac.get("registration") or ac.get("callsign")
        registry = None
        if registry_lookup is not None and tail:
            try:
                registry = registry_lookup(tail)
            except Exception:
                registry = None
        role = ac.get("operator_role")
        type_reg = (registry or {}).get("type_reg")
        individual = bool(type_reg == "1" and not role)
        story = None
        try:
            story = operator_stories.story_for(
                display=ac.get("operator_display"),
                callsign=ac.get("callsign"), individual=individual,
                data=story_data, path=stories_path)
        except Exception:
            story = None
        ledger = None
        if ledger_lookup is not None and tail:
            try:
                ledger = ledger_lookup(tail)
            except Exception:
                ledger = None
        dossier = build_dossier(
            ac, track=(tracks or {}).get((ac.get("hex") or "").lower()),
            registry=registry, ledger=ledger, story=story)
        draft = compose_blurb(dossier)
        text, status = draft, "draft"
        if polish_cfg and polish_cfg.get("enabled"):
            fn = post_fn
            if fn is None and polish_cfg.get("endpoint") \
                    and polish_cfg.get("model"):
                fn = _http_post_fn(polish_cfg["endpoint"],
                                   polish_cfg["model"],
                                   float(polish_cfg.get("timeout_s", 12)))
            forbidden = []
            if dossier.get("individual") and ac.get("operator_display"):
                forbidden = [ac["operator_display"]]
            text, status, _reason = polish_blurb(
                dossier, draft, post_fn=fn, forbidden_names=forbidden,
                max_words=int(polish_cfg.get("max_words",
                                             POLISH_MAX_WORDS)))
        hexkey = (ac.get("hex") or "").lower()
        if not hexkey:
            continue
        order.append(hexkey)
        by_hex[hexkey] = {"dossier": dossier, "blurb": text,
                          "stat_line": stat_line(dossier),
                          "polish_status": status}
    return {"generated_at": now, "order": order, "by_hex": by_hex}


def spotlight(payload, now=None):
    """The payload entry the panel should feature this rotation
    bucket, or None. Rotation: SPOTLIGHT_ROTATE_S-second buckets
    over the ordered cool list."""
    order = (payload or {}).get("order") or []
    by_hex = (payload or {}).get("by_hex") or {}
    live = [h for h in order if h in by_hex]
    if not live:
        return None
    now = time.time() if now is None else now
    return by_hex[live[int(now // SPOTLIGHT_ROTATE_S) % len(live)]]


def context_lines(context, airport_label=None):
    """Panel lines for the no-spotlight fallback, from the state
    context object (flights/context.py's build_context shape).
    Returns [] when there is nothing worth showing. A stale block
    is labelled, never rendered as live."""
    if not context:
        return []
    lines = []
    wblock = context.get("weather") or {}
    weather = wblock.get("metar") or {}
    label = airport_label or wblock.get("station") or "HOME AIRPORT"
    if weather:
        bits = []
        if weather.get("wind_dir_deg") is not None and weather.get("wind_kt"):
            bits.append("wind %03d at %.0f kt" % (
                weather["wind_dir_deg"], weather["wind_kt"]))
        elif weather.get("wind_kt"):
            bits.append("wind variable at %.0f kt" % weather["wind_kt"])
        if weather.get("gust_kt") and bits:
            bits[-1] += " gusting %.0f" % weather["gust_kt"]
        if weather.get("visibility_mi") is not None:
            bits.append("vis %.0f mi" % weather["visibility_mi"])
        if weather.get("ceiling_ft"):
            bits.append("ceiling %s" % _fmt_ft(weather["ceiling_ft"]))
        elif weather.get("cover") in ("CLR", "SKC"):
            bits.append("clear skies")
        if weather.get("flight_category"):
            bits.append(weather["flight_category"])
        if weather.get("temp_c") is not None:
            bits.append("%.0f C" % weather["temp_c"])
        if bits:
            lines.append("%s %s" % (label, " · ".join(bits))
                         + (" · STALE READING" if wblock.get("stale")
                            else ""))
    rc = context.get("runway_config") or {}
    if rc.get("flow"):
        s = "Derived flow %s" % rc["flow"]
        if rc.get("confidence"):
            s += " (%s confidence)" % rc["confidence"]
        arr = rc.get("arrival_runways") or []
        dep = rc.get("departure_runways") or []
        if arr:
            s += " · arrivals " + ", ".join(arr)
        if dep:
            s += " · departures " + ", ".join(dep)
        lines.append(s)
    nas = context.get("airport_status") or {}
    if nas.get("summary"):
        lines.append("FAA NAS, %s: %s" % (label, nas["summary"])
                     + (" (stale)" if nas.get("stale") else ""))
    for alert in (context.get("nws_alerts") or [])[:2]:
        ev = alert.get("event")
        if ev:
            s = "NWS: " + ev
            if alert.get("expires"):
                s += " until " + str(alert["expires"])[5:16].replace("T", " ")
            lines.append(s)
    tfr = context.get("tfr") or {}
    for t in (tfr.get("tfrs") or [])[:2]:
        if t.get("type") and t.get("place"):
            lines.append("TFR: %s - %s, %s" % (
                t["type"], t["place"], t.get("state") or "")
                + (" (stale)" if tfr.get("stale") else ""))
    return lines
