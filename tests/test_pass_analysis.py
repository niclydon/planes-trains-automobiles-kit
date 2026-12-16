"""Pass-ledger and familiarity tests for flights/pass_ledger.py
and flights/pass_analysis.py.

Fixtures are a temp JSONL ledger for fictional tails. Pinned
here: the day summary's timezone-day windowing (a pass belongs
to the day it closed, in the configured home timezone), the
familiarity verdict thresholds, the protected classes that
familiarity can never deprioritize, and the ledger's
idempotent append.
"""
import json
import os
import sys
from datetime import datetime
from zoneinfo import ZoneInfo

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from flights import pass_analysis, pass_ledger

TZ = ZoneInfo("America/Los_Angeles")


def ep(y, mo, d, h, mi=0):
    """An epoch for a wall-clock time in the fixture timezone."""
    return datetime(y, mo, d, h, mi, tzinfo=TZ).timestamp()


def rec(hexid, reg, end, dist=None, calls=None, op=None, td=None):
    r = {"hex": hexid, "registration": reg, "end_epoch": end,
         "start_epoch": end - 300, "callsigns": calls or [],
         "operator_display": op, "type_desc": td}
    if dist is not None:
        r["min_dist_km"] = dist
    return r


def write(path, records):
    with open(path, "w") as f:
        for r in records:
            f.write(json.dumps(r) + "\n")


def test_day_summary_repeats_and_closest(tmp_path):
    path = str(tmp_path / "passes.jsonl")
    now = ep(2026, 12, 15, 12, 0)
    write(path, [
        rec("ac6c45", "N9UJ", ep(2026, 12, 15, 9, 0), 3.2,
            calls=["N9UJ"], td="BELL 206 JetRanger"),
        rec("ac6c45", "N9UJ", ep(2026, 12, 15, 10, 30), 1.5,
            calls=["N9UJ"], td="BELL 206 JetRanger"),
        rec("ac6c45", "N9UJ", ep(2026, 12, 15, 11, 45), 2.1,
            calls=["N9UJ"], td="BELL 206 JetRanger"),
        rec("a77b4f", "N581TG", ep(2026, 12, 15, 10, 40), 13.3,
            calls=["N581TG"], td="HUGHES 500"),
        # yesterday's pass for the same tail: not today, and its
        # 0.9 km must not leak into today's closest list
        rec("ac6c45", "N9UJ", ep(2026, 12, 14, 22, 0), 0.9,
            calls=["N9UJ"], td="BELL 206 JetRanger"),
    ])
    s = pass_analysis.day_summary(now, path=path,
                                  tz_name="America/Los_Angeles")
    assert s["date"] == "2026-12-15"
    assert s["passes_today"] == 4
    assert len(s["repeat_visitors"]) == 1
    g = s["repeat_visitors"][0]
    assert g["registration"] == "N9UJ"
    assert g["passes"] == 3 and g["closest_km"] == 1.5
    assert [c["min_dist_km"] for c in s["closest"]] == [1.5, 2.1, 3.2]


def test_day_summary_missing_ledger_is_zero(tmp_path):
    s = pass_analysis.day_summary(ep(2026, 12, 15, 12, 0),
                                  path=str(tmp_path / "nope.jsonl"))
    assert s["passes_today"] == 0 and s["repeat_visitors"] == []
    assert s["closest"] == []


def test_familiarity_verdicts(tmp_path):
    path = str(tmp_path / "passes.jsonl")
    now = ep(2026, 12, 15, 12, 0)
    records = []
    # a regular: 5 closed passes inside the 7-day window
    for i in range(5):
        records.append(rec("aaaa01", "NREG1",
                           now - (i + 1) * 3600, 4.0))
    # a known tail: 2 passes
    for i in range(2):
        records.append(rec("bbbb02", "NKNWN",
                           now - (i + 1) * 7200, 6.0))
    # an old friend: passes only outside the window
    records.append(rec("cccc03", "NOLD1", now - 30 * 86400, 2.0))
    write(path, records)
    fam = pass_analysis.familiarity(hexid="aaaa01", now=now, path=path)
    assert fam["verdict"] == "regular" and fam["passes_window"] == 5
    fam = pass_analysis.familiarity(registration="NKNWN", now=now,
                                    path=path)
    assert fam["verdict"] == "known" and fam["passes_window"] == 2
    fam = pass_analysis.familiarity(hexid="cccc03", now=now, path=path)
    assert fam["verdict"] == "first_seen" and fam["passes_window"] == 0
    assert fam["last_seen_epoch"] == now - 30 * 86400
    fam = pass_analysis.familiarity(hexid="dddd04", now=now, path=path)
    assert fam["verdict"] == "first_seen"
    assert fam["last_seen_epoch"] is None


def test_alert_priority_rules():
    regular = {"verdict": "regular"}
    first = {"verdict": "first_seen"}
    known = {"verdict": "known"}
    # protected classes win over the regular verdict
    assert pass_analysis.alert_priority(
        ["military aircraft"], regular) == "protected"
    assert pass_analysis.alert_priority(
        ["heard only by our receiver"], regular) == "protected"
    assert pass_analysis.alert_priority(
        ["helicopter", "below 3,000 ft"], regular) == "protected"
    # the kit's own AlertTracker phrasing protects too
    assert pass_analysis.alert_priority(
        ["helicopter", "below 3000 ft"], regular) == "protected"
    # a helicopter at altitude is NOT protected
    assert pass_analysis.alert_priority(
        ["helicopter"], regular) == "low"
    assert pass_analysis.alert_priority(
        ["below 3000 ft"], regular) == "low"
    assert pass_analysis.alert_priority(
        ["widebody"], first) == "high"
    assert pass_analysis.alert_priority(
        ["widebody"], known) == "normal"
    assert pass_analysis.alert_priority(["widebody"], None) == "normal"


def test_append_pass_idempotent(tmp_path):
    path = str(tmp_path / "passes.jsonl")
    r = rec("aaaa01", "NREG1", ep(2026, 12, 15, 9, 0), 4.0)
    assert pass_ledger.append_pass(r, path) is True
    # same hex + start epoch, later end: still the same visit
    r2 = dict(r, end_epoch=r["end_epoch"] + 600)
    assert pass_ledger.append_pass(r2, path) is False
    assert len(pass_ledger.load_passes(path)) == 1


def test_ledger_stats_window(tmp_path):
    path = str(tmp_path / "passes.jsonl")
    now = ep(2026, 12, 15, 12, 0)
    write(path, [
        rec("aaaa01", "NREG1", now - 3600, 4.0),
        rec("aaaa01", "NREG1", now - 7200, 2.5),
        rec("aaaa01", "NREG1", now - 40 * 86400, 1.0),
    ])
    count, last_end, closest, date = pass_ledger.ledger_stats(
        hexid="aaaa01", days=7, now=now, path=path)
    assert count == 2 and closest == 2.5
    assert last_end == now - 3600
