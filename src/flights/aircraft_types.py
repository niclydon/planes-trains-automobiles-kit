#!/usr/bin/env python3
"""aircraft_types.py - ICAO type-code classification helpers.

The alert rules and the map both want to know two things about an
aircraft from its ICAO type designator (the "t" field in ADS-B
feeds, e.g. "B738", "A359", "EC35"): is it a widebody, and is it
a helicopter. These sets are deliberately conservative and cover
the types a home display is likely to meet; an unknown type is
simply neither, never guessed into a class.

Type designators come from ICAO Doc 8643. The lists here are a
practical subset, not the full registry.
"""

# Twin-aisle types, plus the big quad freighters and the MD-11 /
# IL-96 families. Narrowbody freighters and military transports
# are intentionally absent: the alert rule means "a plane a plane
# spotter would call a widebody".
WIDEBODY_TYPES = frozenset({
    # Airbus
    "A306", "A310", "A332", "A333", "A338", "A339",
    "A342", "A343", "A345", "A346",
    "A359", "A35K", "A388",
    # Boeing
    "B742", "B743", "B744", "B748",
    "B762", "B763", "B764",
    "B772", "B773", "B77L", "B77W",
    "B788", "B789", "B78X",
    # McDonnell Douglas / Ilyushin / others
    "MD11", "IL96", "IL86",
})

# Helicopter type designators commonly squawking ADS-B. This is
# a long tail; the ADS-B emitter category "A7" (rotorcraft) is
# the more reliable signal when the feed carries it, and
# is_helicopter() below accepts either.
HELI_TYPES = frozenset({
    # Bell
    "B06", "B06T", "B204", "B205", "B206", "B212", "B222", "B230",
    "B407", "B412", "B427", "B429", "B430", "B505",
    # Airbus Helicopters / Eurocopter / MBB
    "EC25", "EC35", "EC45", "EC55", "EC75",
    "H125", "H130", "H135", "H145", "H155", "H160", "H175", "H215",
    "AS32", "AS35", "AS50", "AS55", "AS65",
    "BK17", "BO10",
    # Robinson
    "R22", "R44", "R66",
    # Sikorsky
    "S55", "S58", "S61", "S64", "S70", "S76", "S92",
    # Leonardo / AgustaWestland
    "A109", "A119", "A139", "A169", "A189",
    # MD Helicopters (note: "MD90" is deliberately absent; that
    # designator is the MD-90 jet airliner, not a helicopter)
    "MD52", "MD60", "EXPL", "HUCO",
    # Others
    "G2CA", "UH1", "H500", "EN48", "CABR",
})


def _norm(type_code):
    if not type_code:
        return ""
    return str(type_code).strip().upper()


def is_widebody(type_code):
    """True if the ICAO type designator is a widebody type."""
    return _norm(type_code) in WIDEBODY_TYPES


def is_helicopter(type_code, category=None):
    """True if the aircraft is a helicopter.

    Two independent signals: the type designator is a known
    helicopter type, or the ADS-B emitter category is "A7",
    which the ADS-B standard defines as rotorcraft. Either one
    is enough; neither is ever inferred from a callsign.
    """
    if category and str(category).strip().upper() == "A7":
        return True
    return _norm(type_code) in HELI_TYPES
