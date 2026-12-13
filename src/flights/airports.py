#!/usr/bin/env python3
"""airports.py - a small built-in table of major airports.

Route data from public feeds usually arrives as bare airport
codes (ICAO or IATA) with no names. This table turns a code into
a display name and, just as importantly, into coordinates: the
route resolver uses the coordinates to sanity-check estimated
routes (an estimate whose airport is nowhere near the aircraft
is discarded, never displayed).

This is a deliberately small table of major airports, not an
aviation database. An airport missing from the table is shown by
its code alone with no invented name; extend the table locally
if your sky needs more.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from common.geo import haversine_km


def _a(iata, name, city, lat, lon):
    return {"iata": iata, "name": name, "city": city,
            "lat": lat, "lon": lon}


# ICAO code -> airport. Coordinates are the airport reference
# point, rounded; good enough for display names and for the
# resolver's coarse (tens of km) acceptance gate.
AIRPORTS = {
    # United States: Pacific and Mountain
    "KSEA": _a("SEA", "Seattle-Tacoma Intl", "Seattle", 47.4502, -122.3088),
    "KBFI": _a("BFI", "Boeing Field", "Seattle", 47.5300, -122.3020),
    "KPDX": _a("PDX", "Portland Intl", "Portland", 45.5898, -122.5951),
    "KSFO": _a("SFO", "San Francisco Intl", "San Francisco", 37.6213, -122.3790),
    "KOAK": _a("OAK", "Oakland Intl", "Oakland", 37.7126, -122.2197),
    "KSJC": _a("SJC", "San Jose Intl", "San Jose", 37.3639, -121.9289),
    "KLAX": _a("LAX", "Los Angeles Intl", "Los Angeles", 33.9416, -118.4085),
    "KONT": _a("ONT", "Ontario Intl", "Ontario", 34.0560, -117.6012),
    "KSNA": _a("SNA", "John Wayne", "Santa Ana", 33.6757, -117.8682),
    "KLGB": _a("LGB", "Long Beach", "Long Beach", 33.8177, -118.1516),
    "KBUR": _a("BUR", "Hollywood Burbank", "Burbank", 34.2007, -118.3585),
    "KSAN": _a("SAN", "San Diego Intl", "San Diego", 32.7338, -117.1933),
    "KLAS": _a("LAS", "Harry Reid Intl", "Las Vegas", 36.0840, -115.1537),
    "KPHX": _a("PHX", "Phoenix Sky Harbor", "Phoenix", 33.4373, -112.0078),
    "KTUS": _a("TUS", "Tucson Intl", "Tucson", 32.1161, -110.9410),
    "KSLC": _a("SLC", "Salt Lake City Intl", "Salt Lake City", 40.7899, -111.9791),
    "KDEN": _a("DEN", "Denver Intl", "Denver", 39.8561, -104.6737),
    "KABQ": _a("ABQ", "Albuquerque Intl Sunport", "Albuquerque", 35.0402, -106.6090),
    "KANC": _a("ANC", "Ted Stevens Anchorage Intl", "Anchorage", 61.1743, -149.9962),
    "PHNL": _a("HNL", "Daniel K. Inouye Intl", "Honolulu", 21.3245, -157.9251),
    "KOGG": _a("OGG", "Kahului", "Kahului", 20.8986, -156.4305),
    # United States: Central
    "KDFW": _a("DFW", "Dallas/Fort Worth Intl", "Dallas", 32.8998, -97.0403),
    "KDAL": _a("DAL", "Dallas Love Field", "Dallas", 32.8471, -96.8518),
    "KIAH": _a("IAH", "George Bush Intercontinental", "Houston", 29.9902, -95.3368),
    "KHOU": _a("HOU", "William P. Hobby", "Houston", 29.6454, -95.2789),
    "KAUS": _a("AUS", "Austin-Bergstrom Intl", "Austin", 30.1975, -97.6664),
    "KSAT": _a("SAT", "San Antonio Intl", "San Antonio", 29.5337, -98.4697),
    "KOKC": _a("OKC", "Will Rogers World", "Oklahoma City", 35.3931, -97.6007),
    "KMSP": _a("MSP", "Minneapolis-St Paul Intl", "Minneapolis", 44.8848, -93.2223),
    "KORD": _a("ORD", "Chicago O'Hare Intl", "Chicago", 41.9742, -87.9073),
    "KMDW": _a("MDW", "Chicago Midway Intl", "Chicago", 41.7868, -87.7522),
    "KSTL": _a("STL", "St Louis Lambert Intl", "St Louis", 38.7487, -90.3700),
    "KMCI": _a("MCI", "Kansas City Intl", "Kansas City", 39.2976, -94.7139),
    "KMEM": _a("MEM", "Memphis Intl", "Memphis", 35.0424, -89.9767),
    "KMSY": _a("MSY", "Louis Armstrong New Orleans Intl", "New Orleans", 29.9934, -90.2580),
    # United States: East and South
    "KATL": _a("ATL", "Hartsfield-Jackson Atlanta Intl", "Atlanta", 33.6407, -84.4277),
    "KCLT": _a("CLT", "Charlotte Douglas Intl", "Charlotte", 35.2144, -80.9473),
    "KRDU": _a("RDU", "Raleigh-Durham Intl", "Raleigh", 35.8801, -78.7880),
    "KDTW": _a("DTW", "Detroit Metro Wayne County", "Detroit", 42.2162, -83.3554),
    "KIND": _a("IND", "Indianapolis Intl", "Indianapolis", 39.7173, -86.2944),
    "KCMH": _a("CMH", "John Glenn Columbus Intl", "Columbus", 39.9980, -82.8919),
    "KCVG": _a("CVG", "Cincinnati/Northern Kentucky Intl", "Cincinnati", 39.0461, -84.6622),
    "KPIT": _a("PIT", "Pittsburgh Intl", "Pittsburgh", 40.4915, -80.2329),
    "KCLE": _a("CLE", "Cleveland Hopkins Intl", "Cleveland", 41.4117, -81.8498),
    "KBUF": _a("BUF", "Buffalo Niagara Intl", "Buffalo", 42.9405, -78.7322),
    "KBNA": _a("BNA", "Nashville Intl", "Nashville", 36.1263, -86.6774),
    "KBWI": _a("BWI", "Baltimore/Washington Intl", "Baltimore", 39.1774, -76.6684),
    "KDCA": _a("DCA", "Ronald Reagan Washington National", "Washington", 38.8512, -77.0402),
    "KIAD": _a("IAD", "Washington Dulles Intl", "Washington", 38.9531, -77.4565),
    "KPHL": _a("PHL", "Philadelphia Intl", "Philadelphia", 39.8744, -75.2424),
    "KEWR": _a("EWR", "Newark Liberty Intl", "Newark", 40.6895, -74.1745),
    "KJFK": _a("JFK", "John F. Kennedy Intl", "New York", 40.6413, -73.7781),
    "KLGA": _a("LGA", "LaGuardia", "New York", 40.7769, -73.8740),
    "KBOS": _a("BOS", "Boston Logan Intl", "Boston", 42.3656, -71.0096),
    "KPVD": _a("PVD", "Rhode Island T. F. Green Intl", "Providence", 41.7240, -71.4282),
    "KMIA": _a("MIA", "Miami Intl", "Miami", 25.7959, -80.2870),
    "KFLL": _a("FLL", "Fort Lauderdale-Hollywood Intl", "Fort Lauderdale", 26.0726, -80.1527),
    "KPBI": _a("PBI", "Palm Beach Intl", "West Palm Beach", 26.6832, -80.0956),
    "KMCO": _a("MCO", "Orlando Intl", "Orlando", 28.5455, -81.3081),
    "KTPA": _a("TPA", "Tampa Intl", "Tampa", 27.9755, -82.5332),
    "KRSW": _a("RSW", "Southwest Florida Intl", "Fort Myers", 26.5362, -81.7552),
    # Canada
    "CYVR": _a("YVR", "Vancouver Intl", "Vancouver", 49.1967, -123.1815),
    "CYYZ": _a("YYZ", "Toronto Pearson Intl", "Toronto", 43.6777, -79.6248),
    "CYUL": _a("YUL", "Montreal-Trudeau Intl", "Montreal", 45.4706, -73.7408),
    "CYYC": _a("YYC", "Calgary Intl", "Calgary", 51.1315, -114.0103),
    "CYOW": _a("YOW", "Ottawa Macdonald-Cartier Intl", "Ottawa", 45.3225, -75.6692),
    # Europe
    "EGLL": _a("LHR", "London Heathrow", "London", 51.4700, -0.4543),
    "EGKK": _a("LGW", "London Gatwick", "London", 51.1537, -0.1821),
    "EIDW": _a("DUB", "Dublin", "Dublin", 53.4213, -6.2701),
    "EHAM": _a("AMS", "Amsterdam Schiphol", "Amsterdam", 52.3105, 4.7683),
    "EDDF": _a("FRA", "Frankfurt Main", "Frankfurt", 50.0379, 8.5622),
    "EDDM": _a("MUC", "Munich", "Munich", 48.3538, 11.7861),
    "EDDB": _a("BER", "Berlin Brandenburg", "Berlin", 52.3622, 13.7625),
    "LFPG": _a("CDG", "Paris Charles de Gaulle", "Paris", 49.0097, 2.5479),
    "LFMN": _a("NCE", "Nice Cote d'Azur", "Nice", 43.6584, 7.2159),
    "LEMD": _a("MAD", "Adolfo Suarez Madrid-Barajas", "Madrid", 40.4983, -3.5676),
    "LEBL": _a("BCN", "Josep Tarradellas Barcelona-El Prat", "Barcelona", 41.2974, 2.0833),
    "LPPT": _a("LIS", "Humberto Delgado (Lisbon)", "Lisbon", 38.7742, -9.1342),
    "LSZH": _a("ZRH", "Zurich", "Zurich", 47.4647, 8.5492),
    "LSGG": _a("GVA", "Geneva", "Geneva", 46.2381, 6.1090),
    "LIRF": _a("FCO", "Rome Fiumicino (Leonardo da Vinci)", "Rome", 41.8003, 12.2500),
    "LIMC": _a("MXP", "Milan Malpensa", "Milan", 45.6306, 8.7281),
    "EKCH": _a("CPH", "Copenhagen Kastrup", "Copenhagen", 55.6180, 12.6560),
    "ENGM": _a("OSL", "Oslo Gardermoen", "Oslo", 60.1939, 11.1004),
    "ESSA": _a("ARN", "Stockholm Arlanda", "Stockholm", 59.6519, 17.9186),
    "EFHK": _a("HEL", "Helsinki Vantaa", "Helsinki", 60.3172, 24.9633),
    "LGAV": _a("ATH", "Athens Intl", "Athens", 37.9364, 23.9445),
    "LTFM": _a("IST", "Istanbul", "Istanbul", 41.2753, 28.7519),
}

# IATA -> ICAO, for feeds that report IATA codes.
_BY_IATA = {v["iata"]: k for k, v in AIRPORTS.items()}


def lookup(code):
    """Airport record for an ICAO or IATA code, or None.

    Returns a copy with the ICAO code included under "icao".
    Unknown codes return None: callers show the bare code rather
    than an invented name.
    """
    if not code:
        return None
    c = str(code).strip().upper()
    rec = AIRPORTS.get(c)
    if rec is None and c in _BY_IATA:
        c = _BY_IATA[c]
        rec = AIRPORTS.get(c)
    if rec is None:
        return None
    out = dict(rec)
    out["icao"] = c
    return out


def airport_distance_km(code, lat, lon):
    """Distance in km from (lat, lon) to the airport, or None if
    the code is not in the table."""
    rec = lookup(code)
    if rec is None or lat is None or lon is None:
        return None
    return haversine_km(lat, lon, rec["lat"], rec["lon"])
