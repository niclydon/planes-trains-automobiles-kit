import os
import sys
from datetime import datetime

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from transit.providers.jsonapi import JsonApiProvider


def epoch(iso):
    return datetime.fromisoformat(iso).timestamp()


# A canned predictions payload from an invented agency: route
# "R1", stop "stop-a", places that do not exist. One departure
# is a live prediction (vehicle + status), one is the schedule
# showing through (no vehicle, no status), one has no time at
# all and must be dropped rather than invented.
PAYLOAD = {
    "data": [
        {
            "id": "pred-1",
            "type": "prediction",
            "attributes": {
                "arrival_time": "2026-01-01T12:09:00-05:00",
                "departure_time": "2026-01-01T12:10:00-05:00",
                "direction_id": 0,
                "status": "On time",
                "schedule_relationship": "SCHEDULED",
            },
            "relationships": {
                "route": {"data": {"id": "R1", "type": "route"}},
                "trip": {"data": {"id": "trip-1", "type": "trip"}},
                "vehicle": {"data": {"id": "veh-1", "type": "vehicle"}},
                "stop": {"data": {"id": "stop-a", "type": "stop"}},
            },
        },
        {
            "id": "pred-2",
            "type": "prediction",
            "attributes": {
                "arrival_time": "2026-01-01T12:24:00-05:00",
                "departure_time": "2026-01-01T12:25:00-05:00",
                "direction_id": 1,
                "status": None,
                "schedule_relationship": "SCHEDULED",
            },
            "relationships": {
                "route": {"data": {"id": "R1", "type": "route"}},
                "trip": {"data": {"id": "trip-2", "type": "trip"}},
                "vehicle": {"data": None},
                "stop": {"data": {"id": "stop-a", "type": "stop"}},
            },
        },
        {
            "id": "pred-3",
            "type": "prediction",
            "attributes": {
                "arrival_time": None,
                "departure_time": None,
                "direction_id": 0,
                "status": None,
                "schedule_relationship": "SCHEDULED",
            },
            "relationships": {
                "route": {"data": {"id": "R1", "type": "route"}},
                "trip": {"data": {"id": "trip-3", "type": "trip"}},
                "vehicle": {"data": None},
                "stop": {"data": {"id": "stop-a", "type": "stop"}},
            },
        },
    ],
    "included": [
        {
            "id": "trip-1",
            "type": "trip",
            "attributes": {"headsign": "Northgate", "direction_id": 0},
        },
        {
            "id": "trip-2",
            "type": "trip",
            "attributes": {"headsign": "Southfield", "direction_id": 1},
        },
        {
            "id": "trip-3",
            "type": "trip",
            "attributes": {"headsign": "Northgate", "direction_id": 0},
        },
    ],
}


def provider():
    return JsonApiProvider({"base_url": "https://example.invalid/v3"})


def test_realtime_departure_parsed():
    deps = provider().parse_predictions(PAYLOAD)
    live = [d for d in deps if d["trip_id"] == "trip-1"]
    assert len(live) == 1
    d = live[0]
    assert d["route"] == "R1"
    assert d["direction_id"] == 0
    assert d["headsign"] == "Northgate"
    assert d["status"] == "On time"
    assert d["realtime"] is True
    assert d["predicted"] == epoch("2026-01-01T12:10:00-05:00")
    assert d["scheduled"] is None


def test_scheduled_only_departure_flagged_not_realtime():
    deps = provider().parse_predictions(PAYLOAD)
    sched = [d for d in deps if d["trip_id"] == "trip-2"]
    assert len(sched) == 1
    d = sched[0]
    assert d["realtime"] is False
    assert d["headsign"] == "Southfield"
    assert d["direction_id"] == 1
    # The one time it has is the schedule, and `predicted` falls
    # back to it so the board can still sort and show it.
    assert d["scheduled"] == epoch("2026-01-01T12:25:00-05:00")
    assert d["predicted"] == d["scheduled"]


def test_departure_with_no_time_is_omitted():
    deps = provider().parse_predictions(PAYLOAD)
    assert [d["trip_id"] for d in deps] == ["trip-1", "trip-2"]


def test_departures_filters_by_route(monkeypatch):
    p = provider()
    monkeypatch.setattr(p, "_get", lambda path, params: PAYLOAD)
    assert len(p.departures("stop-a")) == 2
    assert p.departures("stop-a", route_ids=["Other"]) == []
    assert len(p.departures("stop-a", route_ids=["R1"])) == 2
