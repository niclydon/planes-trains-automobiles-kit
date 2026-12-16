"""Aviation language layer for the ATC source (design: docs/atc-source.md).

Pure functions over transcript text, in the same deterministic
spirit as triage.py: no model, no I/O, nothing here touches the
network or the store. Two jobs:

  extract_callsigns(text)    spoken callsigns -> ICAO callsign
                             candidates with confidences. Airline
                             telephony names ("JetBlue") map through
                             the TELEPHONY table below to ICAO
                             designators (JBU); general-aviation
                             tails spoken digit/phonetic by digit
                             ("six eight five delta whiskey") map
                             to N-number form (N685DW).

  extract_phraseology(text)  the structured content of a clearance:
                             runway, altitude, heading, squawk,
                             go-around, emergency declaration, and
                             frequency-change instructions.

Both run over a digit-normalised view of the text: number words
("two one six six", "three twenty one", "one zero thousand") are
first collapsed to digit strings ("2166", "321", "10 thousand") so
the grammars below work on digits. Multiplier words (thousand,
hundred) and the decimal marker (point) survive normalisation
because the altitude and frequency grammars need them.

ASR reality check: these functions assume the transcript is roughly
faithful. Parakeet on narrowband AM airband audio will mishear
digits and drop words; the confidences here are extraction
confidences given the text, not probabilities that the text is
right. The matcher (matcher.py) is where a wrong digit gets its
one chance at a fuzzy match, and only when it is unambiguous.
"""

from __future__ import annotations

import re

# ---------------------------------------------------------------------
# Number words
# ---------------------------------------------------------------------

DIGIT_WORDS = {
    "zero": "0", "oh": "0", "o": "0",
    "one": "1", "two": "2", "three": "3", "four": "4", "five": "5",
    "six": "6", "seven": "7", "eight": "8", "nine": "9",
    "niner": "9",
}

TENS_WORDS = {
    "twenty": "2", "thirty": "3", "forty": "4", "fifty": "5",
    "sixty": "6", "seventy": "7", "eighty": "8", "ninety": "9",
}

PHONETIC = {
    "alpha": "A", "alfa": "A", "bravo": "B", "charlie": "C",
    "delta": "D", "echo": "E", "foxtrot": "F", "golf": "G",
    "hotel": "H", "india": "I", "juliet": "J", "juliett": "J",
    "kilo": "K", "lima": "L", "mike": "M", "november": "N",
    "oscar": "O", "papa": "P", "quebec": "Q", "romeo": "R",
    "sierra": "S", "tango": "T", "uniform": "U", "victor": "V",
    "whiskey": "W", "whisky": "W", "xray": "X", "x-ray": "X",
    "yankee": "Y", "zulu": "Z",
}

_TOKEN_RE = re.compile(r"[a-z]+|\d+(?:\.\d+)?")


def _tokens(text: str) -> list[str]:
    return _TOKEN_RE.findall(text.lower().replace("-", " "))


def _is_number_token(tok: str) -> bool:
    return (tok in DIGIT_WORDS or tok in TENS_WORDS
            or tok in ("point", "decimal") or tok[0].isdigit())


def _parse_number_run(tokens: list[str], i: int) -> tuple[str | None, int]:
    """Parse a run of number tokens starting at tokens[i].

    Returns (digit_string, next_index) or (None, i) when tokens[i]
    does not start a number. Tens words combine with a following
    digit word ("twenty one" -> "21"); a trailing "point" introduces
    a fractional part ("point eight five" -> ".85"). Multiplier
    words (thousand/hundred) are NOT consumed: they are left for
    the caller's grammar.
    """
    out: list[str] = []
    seen_point = False
    start = i
    while i < len(tokens):
        tok = tokens[i]
        if tok in DIGIT_WORDS:
            out.append(DIGIT_WORDS[tok])
            i += 1
        elif tok in TENS_WORDS:
            if i + 1 < len(tokens) and tokens[i + 1] in DIGIT_WORDS:
                out.append(TENS_WORDS[tok] + DIGIT_WORDS[tokens[i + 1]])
                i += 2
            else:
                out.append(TENS_WORDS[tok] + "0")
                i += 1
        elif tok[0].isdigit():
            out.append(tok)
            if "." in tok:
                seen_point = True
            i += 1
        elif tok in ("point", "decimal") and out and not seen_point:
            out.append(".")
            seen_point = True
            i += 1
        else:
            break
    if not out or out == ["."]:
        return None, start
    return "".join(out), i


def normalize_numbers(text: str) -> str:
    """Collapse spoken number runs to digit strings.

    "jetblue two one six six" -> "jetblue 2166";
    "descend and maintain one zero thousand" -> "... 10 thousand";
    "contact departure one two four point eight five" -> "... 124.85".
    Non-number words pass through untouched.
    """
    tokens = _tokens(text)
    out: list[str] = []
    i = 0
    while i < len(tokens):
        if _is_number_token(tokens[i]):
            digits, i = _parse_number_run(tokens, i)
            if digits is not None:
                out.append(digits)
                continue
        out.append(tokens[i])
        i += 1
    return " ".join(out)


# ---------------------------------------------------------------------
# Callsigns
# ---------------------------------------------------------------------

# Telephony designator (as spoken, lower case) -> ICAO designator.
# Data, not code: extend this table when a new carrier shows up in
# the transcripts. Only unambiguous designators are listed; "virgin"
# alone is deliberately absent (Virgin Atlantic VIR vs Virgin
# America / Alaska-era usage), as is any name shared by two carriers.
TELEPHONY: dict[str, str] = {
    "jetblue": "JBU",
    "jet blue": "JBU",
    "delta": "DAL",
    "american": "AAL",
    "united": "UAL",
    "southwest": "SWA",
    "alaska": "ASA",
    "spirit": "NKS",
    "spirit wings": "NKS",
    "frontier": "FFT",
    "frontier flight": "FFT",
    "hawaiian": "HAL",
    "cape air": "KAP",
    "brickyard": "RPA",       # Republic Airways
    "blue streak": "JIA",     # PSA Airlines
    "envoy": "ENY",           # Envoy Air
    "envoy air": "ENY",
    "endeavor": "EDV",        # Endeavor Air
    "endeavor air": "EDV",
    "wisconsin": "AWI",       # Air Wisconsin
    "air wisconsin": "AWI",
    "jazz": "JZA",            # Jazz Aviation
    "speedbird": "BAW",       # British Airways
    "british airways": "BAW",
    "shamrock": "EIN",        # Aer Lingus
    "aer lingus": "EIN",
    "virgin atlantic": "VIR",
    "lufthansa": "DLH",
    "air canada": "ACA",
    "westjet": "WJA",
    "west jet": "WJA",
    "porter": "POE",
    "fedex": "FDX",
    "fed ex": "FDX",
    "ups": "UPS",
    "air france": "AFR",
    "klm": "KLM",
    "iberia": "IBE",
    "turkish": "THY",
    "emirates": "UAE",
    "qatar": "QTR",
    "swiss": "SWR",
    "austrian": "AUA",
    "scandinavian": "SAS",
    "finnair": "FIN",
    "tap": "TAP",
    "avianca": "AVA",
    "copa": "CMP",
    "aeromexico": "AMX",
    "volaris": "VOI",
    "caribbean": "BWA",
    "icelandair": "ICE",
    "condor": "CFG",
    "sun country": "SCX",
    "allegiant": "AAY",
    "avelo": "VXP",
    "breeze": "MXY",
}

_KNOWN_ICAO = frozenset(TELEPHONY.values())

# Aircraft type words pilots say in front of a GA tail number.
GA_TYPE_WORDS = {
    "cessna", "piper", "mooney", "cirrus", "beech", "beechcraft",
    "diamond", "grumman", "robinson", "helicopter", "bonanza",
    "cherokee", "skyhawk", "warrior", "archer", "seneca", "baron",
    "king air", "pilatus", "tbm", "citation",
}

_ICAO_IN_TEXT_RE = re.compile(r"\b([A-Z]{3})(\d{1,4})([A-Z])?\b")
_NNUMBER_TAIL_RE = re.compile(r"^\d{1,5}[A-Z]{0,2}$")


def _candidate(callsign: str, confidence: float, spoken: str) -> dict:
    return {"callsign": callsign, "confidence": confidence,
            "spoken": spoken}


def _telephony_candidates(tokens: list[str]) -> list[dict]:
    out = []
    names = sorted(TELEPHONY, key=lambda n: -len(n.split()))
    for name in names:
        words = name.split()
        n = len(words)
        for i in range(len(tokens) - n + 1):
            if tokens[i:i + n] != words:
                continue
            digits, j = _parse_number_run(tokens, i + n)
            if digits is None or "." in digits or not digits.isdigit():
                continue
            if not 1 <= len(digits) <= 4:
                continue
            suffix = ""
            conf = 0.95
            if j < len(tokens) and tokens[j] in PHONETIC:
                suffix = PHONETIC[tokens[j]]
                conf = 0.9
            out.append(_candidate(TELEPHONY[name] + digits + suffix,
                                  conf, " ".join(tokens[i:j])))
    return out


def _parse_tail(tokens: list[str], i: int) -> tuple[str | None, int]:
    """Parse a GA tail from tokens[i]: digit words / numerals mixed
    with phonetic letters ("six eight five delta whiskey")."""
    chars: list[str] = []
    start = i
    while i < len(tokens):
        tok = tokens[i]
        if tok in DIGIT_WORDS:
            chars.append(DIGIT_WORDS[tok])
            i += 1
        elif tok in TENS_WORDS:
            if i + 1 < len(tokens) and tokens[i + 1] in DIGIT_WORDS:
                chars.append(TENS_WORDS[tok] + DIGIT_WORDS[tokens[i + 1]])
                i += 2
            else:
                chars.append(TENS_WORDS[tok] + "0")
                i += 1
        elif tok[0].isdigit() and "." not in tok:
            chars.append(tok)
            i += 1
        elif tok in PHONETIC and tok != "november":
            chars.append(PHONETIC[tok])
            i += 1
        else:
            break
    tail = "".join(chars)
    if i == start or not _NNUMBER_TAIL_RE.match(tail):
        return None, start
    if not any(c.isdigit() for c in tail):
        return None, start
    # Letters, when present, trail the digits in an N-number.
    if re.search(r"[A-Z]", tail) and not re.match(r"^\d+[A-Z]{0,2}$", tail):
        return None, start
    return tail, i


def _ga_candidates(tokens: list[str]) -> list[dict]:
    out = []
    for i, tok in enumerate(tokens):
        conf = None
        start = None
        if tok == "november":
            conf, start = 0.85, i + 1
        elif tok in GA_TYPE_WORDS:
            conf, start = 0.75, i + 1
            if tok == "king" and i + 1 < len(tokens) \
                    and tokens[i + 1] == "air":
                start = i + 2
        if conf is None or start is None:
            continue
        tail, _ = _parse_tail(tokens, start)
        if tail and len(tail) >= 3:
            out.append(_candidate("N" + tail, conf,
                                  " ".join(tokens[i:start]) + " " + tail))
    return out


def extract_callsigns(text: str) -> list[dict]:
    """Spoken callsigns in a transcript -> ICAO candidates.

    Returns [{callsign, confidence, spoken}], best confidence first,
    deduplicated by callsign. An airline name with no flight number
    produces no candidate: it cannot be matched to an aircraft.
    """
    tokens = _tokens(text)
    found: dict[str, dict] = {}

    def add(cand: dict):
        cur = found.get(cand["callsign"])
        if cur is None or cand["confidence"] > cur["confidence"]:
            found[cand["callsign"]] = cand

    for cand in _telephony_candidates(tokens):
        add(cand)
    for cand in _ga_candidates(tokens):
        add(cand)
    # Callsigns the ASR already rendered in ICAO form ("JBU2166").
    for m in _ICAO_IN_TEXT_RE.finditer(text.upper()):
        if m.group(1) in _KNOWN_ICAO:
            add(_candidate(m.group(1) + m.group(2) + (m.group(3) or ""),
                           0.98, m.group(0)))
    return sorted(found.values(),
                  key=lambda c: -c["confidence"])


# ---------------------------------------------------------------------
# Phraseology
# ---------------------------------------------------------------------

_FACILITIES = ("departure", "approach", "tower", "ground", "center",
               "centre", "clearance", "radio", "control")


def _runway(norm: str) -> str | None:
    m = re.search(r"runway\s+(\d{1,2})\s*(left|right|center|centre)?",
                  norm)
    if not m:
        return None
    rwy = f"{int(m.group(1)):02d}"
    if m.group(2):
        rwy += {"left": "L", "right": "R"}.get(m.group(2), "C")
    return rwy


def _altitude(norm: str) -> tuple[int | None, str | None]:
    m = re.search(r"flight level\s+(\d{3})", norm)
    verb = None
    vm = re.search(r"\b(climb|descend)\b", norm)
    if vm:
        verb = vm.group(1)
    if m:
        return int(m.group(1)) * 100, verb or "maintain"
    m = re.search(
        r"(?:climb|descend|maintain)(?:\s+and)?\s*(?:maintain\s+)?"
        r"(\d+)\s*thousand(?:\s+(\d+)\s*hundred)?", norm)
    if m:
        return (int(m.group(1)) * 1000
                + int(m.group(2) or 0) * 100), verb or "maintain"
    m = re.search(
        r"(?:climb|descend|maintain)(?:\s+and)?\s*(?:maintain\s+)?"
        r"(\d{4,5})\b", norm)
    if m:
        return int(m.group(1)), verb or "maintain"
    return None, None


def _heading(norm: str) -> tuple[int | None, str | None]:
    m = re.search(r"turn\s+(left|right)\s+heading\s+(\d{2,3})", norm)
    if m and 1 <= int(m.group(2)) <= 360:
        return int(m.group(2)), m.group(1)
    m = re.search(r"(?:fly\s+)?heading\s+(\d{2,3})", norm)
    if m and 1 <= int(m.group(1)) <= 360:
        return int(m.group(1)), None
    return None, None


def _frequency_change(norm: str) -> dict | None:
    m = re.search(r"contact\s+([a-z ]*?)\s*(\d{3}\.\d{1,3})\b", norm)
    if not m:
        return None
    words = m.group(1)
    facility = next((f for f in _FACILITIES if f in words), None)
    return {"contact_facility": facility,
            "contact_freq_mhz": float(m.group(2))}


def extract_phraseology(text: str) -> dict:
    """Structured content of one ATC transmission.

    Keys present only when found: callsign-independent fields are
    runway, takeoff_clearance / landing_clearance (True), altitude_ft
    + altitude_verb, heading_deg + turn, go_around (True), emergency
    (True), squawk, contact_facility + contact_freq_mhz.
    """
    norm = normalize_numbers(text.lower())
    out: dict = {}
    rwy = _runway(norm)
    if rwy:
        out["runway"] = rwy
    if "cleared for takeoff" in norm:
        out["takeoff_clearance"] = True
    if "cleared to land" in norm:
        out["landing_clearance"] = True
    alt, verb = _altitude(norm)
    if alt is not None:
        out["altitude_ft"] = alt
        out["altitude_verb"] = verb
    hdg, turn = _heading(norm)
    if hdg is not None:
        out["heading_deg"] = hdg
        if turn:
            out["turn"] = turn
    if re.search(r"\bgo\s?around\b", norm) or "going around" in norm \
            or "missed approach" in norm:
        out["go_around"] = True
    m = re.search(r"squawk(?:ing)?\s+(\d{4})", norm)
    if m:
        out["squawk"] = m.group(1)
    if re.search(r"\bmayday\b", norm) \
            or re.search(r"\bpan[ -]?pan\b", norm) \
            or re.search(r"declar\w*\s+(an\s+)?emergency", norm) \
            or out.get("squawk") in ("7700", "7600", "7500"):
        out["emergency"] = True
    fc = _frequency_change(norm)
    if fc:
        out.update(fc)
    return out
