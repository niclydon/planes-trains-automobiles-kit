"""Scanner family tests: store, triage, ingest, producer,
glossary, config adapter, MCP service, and the display
overlay seam.

Everything runs against temp dirs and a fake transcriber;
the only external tool exercised is ffmpeg (decoding a
generated WAV), which ingest requires by contract. Fixtures
are fictional: a Seattle-flavoured county fire feed and an
ATC feed named atc-tower.
"""
import json
import os
import sys
import time
import wave

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from scanner import (alert_producer, config as scan_config,  # noqa: E402
                     glossary, ingest, triage)
from scanner.store import Store

T0 = 1797500000.0


def _wav(path, seconds=0.2, rate=16000):
    import math
    import struct
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        frames = b"".join(
            struct.pack("<h", int(6000 * math.sin(2 * math.pi * 440 * i / rate)))
            for i in range(int(rate * seconds)))
        w.writeframes(frames)


# --- store -------------------------------------------------------------

def test_store_roundtrip_and_search(tmp_path):
    store = Store(str(tmp_path / "scanner.db"))
    sid = store.add_segment("county-fire", T0, T0 + 20,
                            "Engine 31 responding to a working fire "
                            "on Rainier Avenue", talkgroup="Fire Dispatch",
                            external_id="call-1")
    store.add_segment("county-fire", T0 + 60, T0 + 80,
                      "Ladder 7 clearing the scene",
                      talkgroup="Fire Dispatch", external_id="call-2")
    eid = store.add_event("county-fire", "working_fire", T0, sid,
                          "working fire on Rainier Avenue",
                          {"addresses": ["Rainier Avenue"]})
    assert store.counts() == {"segments": 2, "events": 1}
    hits = store.search("working fire")
    assert [h["id"] for h in hits] == [sid]
    evs = store.events(kind="working_fire")
    assert evs[0]["id"] == eid and evs[0]["detail"]["addresses"]
    tgs = store.talkgroups()
    assert tgs[0]["talkgroup"] == "Fire Dispatch" and tgs[0]["n"] == 2
    ctx = store.context(T0 - 10, T0 + 30)
    assert [c["id"] for c in ctx] == [sid]


def test_store_prune_by_age(tmp_path):
    store = Store(str(tmp_path / "scanner.db"))
    store.add_segment("f", T0 - 40 * 86400, T0 - 40 * 86400 + 10, "old")
    store.add_segment("f", T0, T0 + 10, "new")
    removed = store.prune(30, now=T0)
    assert removed == 1 and store.counts()["segments"] == 1


# --- triage --------------------------------------------------------------

def test_triage_kinds_and_extraction():
    evs = triage.triage_segment(
        "Engine 31 on scene, working fire at 1200 Martin Luther King Way, "
        "requesting a second alarm.")
    kinds = {e["kind"] for e in evs}
    assert "working_fire" in kinds
    wf = next(e for e in evs if e["kind"] == "working_fire")
    assert any("Martin Luther King" in a for a in wf["detail"]["addresses"])


def test_triage_local_watch_tiers():
    cfg = {"tier1": ["Beacon Hill"],
           "tier2": ["King Street Station"],
           "context_words": ["fire", "crash"]}
    # tier 1 fires on any mention
    evs = triage.triage_segment("Unit 4 passing Beacon Hill now.",
                                local_watch=cfg)
    assert any(e["kind"] == "local_watch" for e in evs)
    # tier 2 needs a context word
    evs = triage.triage_segment("Next stop King Street Station.",
                                local_watch=cfg)
    assert not any(e["kind"] == "local_watch" for e in evs)
    evs = triage.triage_segment(
        "Crash reported at King Street Station.", local_watch=cfg)
    hit = next(e for e in evs if e["kind"] == "local_watch")
    assert hit["detail"]["local_watch"]["place"] == "King Street Station"
    assert hit["detail"]["local_watch"]["tier"] == 2


def test_triage_stem_variants_are_config_data():
    triage.set_stem_variants({"rainier": ["rain year"]})
    try:
        cfg = {"tier1": ["Rainier Avenue"], "tier2": [],
               "context_words": []}
        evs = triage.triage_segment("Fire on Rain Year Avenue.",
                                    local_watch=cfg)
        assert any(e["kind"] == "local_watch" for e in evs)
    finally:
        triage.set_stem_variants({})


def test_triage_atc_kinds_carry_aviation_fields():
    evs = triage.triage_segment(
        "Speedbird 249, mayday mayday, engine fire, request "
        "immediate return.")
    em = [e for e in evs if e["kind"] == "atc_emergency"]
    assert em and "callsigns" in em[0]["detail"]


# --- ingest ---------------------------------------------------------------

def test_ingest_watch_dir_with_fake_transcriber(tmp_path):
    feed_dir = tmp_path / "feeds" / "county-fire"
    feed_dir.mkdir(parents=True)
    call = feed_dir / "call-1.wav"
    _wav(str(call))
    (feed_dir / "call-1.json").write_text(json.dumps(
        {"talkgroup": "Fire Dispatch", "start_time": T0}))
    store = Store(str(tmp_path / "scanner.db"))
    src = ingest.DirectorySource(str(feed_dir))

    def fake_transcriber(pcm):
        assert len(pcm) > 0
        return "Engine 31, working fire on Rainier Avenue."

    stats = ingest.ingest_files(store, "county-fire", src,
                                 fake_transcriber)
    assert stats["files"] == 1 and stats["segments"] == 1
    assert stats["events"] >= 1 and stats["errors"] == []
    # second pass: already-ingested files are skipped
    stats = ingest.ingest_files(store, "county-fire", src,
                                 fake_transcriber)
    assert stats["files"] == 0
    assert store.talkgroups()[0]["talkgroup"] == "Fire Dispatch"


# --- alert producer ---------------------------------------------------------

def _store_with_events(tmp_path):
    store = Store(str(tmp_path / "scanner.db"))
    sid = store.add_segment("county-fire", T0, T0 + 20, "x",
                            talkgroup="Fire Dispatch")
    tg = {"talkgroup": "Fire Dispatch"}
    store.add_event("county-fire", "working_fire", T0, sid,
                    "working fire sentence",
                    {**tg, "addresses": ["1200 Martin Luther King Way"]})
    store.add_event("county-fire", "working_fire", T0 + 120, sid,
                    "still working", {**tg, "addresses": []})
    store.add_event("county-fire", "search", T0 + 60, sid,
                    "search underway", {**tg, "addresses": []})
    return store


def test_producer_chains_and_writes_nine_fields(tmp_path):
    _store_with_events(tmp_path)
    out = tmp_path / "scanner-alerts.json"
    prod = alert_producer.AlertProducer(
        db_path=str(tmp_path / "scanner.db"), catalog_path=None,
        state_path=str(tmp_path / "state.json"), out_path=str(out),
        jsonl_path=str(tmp_path / "alerts.jsonl"),
        config_path=None, start_at_now=False)
    prod.poll_once(now=T0 + 130)
    doc = json.loads(out.read_text())
    # all three events chain into ONE incident: same feed +
    # talkgroup, gaps under CHAIN_GAP_S - and the incident's
    # kind is the chain's highest-priority one (working_fire),
    # its expiry runs from the newest event.
    assert len(doc["alerts"]) == 1
    a = doc["alerts"][0]
    assert set(a.keys()) == {"id", "kind", "severity", "feed",
                             "talkgroup", "summary", "excerpt",
                             "at", "expires"}
    assert a["kind"] == "working_fire" and a["severity"] == "high"
    assert a["summary"].startswith("Working fire")
    assert a["expires"] == T0 + 120 + alert_producer.EXPIRY_S


def test_producer_feed_allowlist_and_atc_rule(tmp_path):
    store = Store(str(tmp_path / "scanner.db"))
    sid = store.add_segment("county-fire", T0, T0 + 20, "x",
                            talkgroup="Fire Dispatch")
    store.add_event("county-fire", "medevac", T0, sid, "medevac",
                    {"talkgroup": "Fire Dispatch", "addresses": []})
    sid2 = store.add_segment("atc-tower", T0, T0 + 20, "y",
                             talkgroup=None)
    store.add_event("atc-tower", "go_around", T0, sid2, "go around",
                    {"addresses": []})
    store.add_event("atc-tower", "atc_emergency", T0 + 30, sid2,
                    "mayday", {"addresses": []})
    out = tmp_path / "alerts.json"
    prod = alert_producer.AlertProducer(
        db_path=str(tmp_path / "scanner.db"), catalog_path=None,
        state_path=str(tmp_path / "state.json"), out_path=str(out),
        jsonl_path=None, config_path=None, start_at_now=False,
        feed_kinds={"county-fire": frozenset({"working_fire"})},
        atc_feed="atc-tower")
    prod.poll_once(now=T0 + 60)
    doc = json.loads(out.read_text())
    kinds = {(a["feed"], a["kind"]) for a in doc["alerts"]}
    # medevac is not in county-fire's allowlist; go_around never
    # surfaces from the ATC feed; atc_emergency does.
    assert kinds == {("atc-tower", "atc_emergency")}


# --- glossary ---------------------------------------------------------------

def test_glossary_sweep_seed_and_exclusions(tmp_path):
    store = Store(str(tmp_path / "scanner.db"))
    store.add_segment("county-fire", T0, T0 + 10,
                      "Engine 31 requests a code 12 at the scene.")
    store.add_segment("atc-tower", T0 + 20, T0 + 30,
                      "Tower, code 12 acknowledged on frequency.")
    gdb = str(tmp_path / "glossary.db")
    report = glossary.run_sweep(
        gdb, str(tmp_path / "scanner.db"),
        excluded_feeds=("atc-tower",),
        seed_terms=[{"term": "Code 12",
                     "meaning": "A staging request, per the "
                                "deployment's corpus.",
                     "basis": "corpus-inferred",
                     "confidence": 0.6,
                     "reasoning": "Fixture seed."}])
    assert report["segments_scanned"] == 2
    conn = _connect(gdb)
    term = glossary.get_term(conn, "Code 12")
    assert term is not None and term["status"] == "inferred"
    # only the county-fire segment accrued an instance: the
    # ATC feed is excluded from accrual by configuration
    assert glossary.instance_count(conn, term["id"]) == 1
    # idempotent: a second sweep accrues nothing new
    report2 = glossary.run_sweep(gdb, str(tmp_path / "scanner.db"),
                                 excluded_feeds=("atc-tower",))
    assert report2["segments_scanned"] == 0


def _connect(path):
    import sqlite3
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    return conn


# --- config adapter ---------------------------------------------------------

def test_config_adapter_rejects_hosted_kinds():
    cfg = {"paths": {"data_dir": "data"},
           "scanner": {"feeds": [{"id": "hosted", "kind": "calls_api"}]}}
    try:
        scan_config.feeds(cfg)
    except ValueError as e:
        assert "own-receiver" in str(e)
    else:
        raise AssertionError("calls_api kind must be rejected")


def test_config_adapter_paths_and_kinds(tmp_path):
    cfg = {"paths": {"data_dir": str(tmp_path)},
           "scanner": {"atc_feed_id": "atc-tower",
                       "feeds": [
                           {"id": "county-fire", "kind": "watch_dir",
                            "path": "feeds/county-fire",
                            "alert_kinds": ["working_fire"]},
                           {"id": "muted", "kind": "file",
                            "path": "x.wav", "enabled": False}]}}
    assert scan_config.store_path(cfg) == str(tmp_path / "scanner.db")
    kinds = scan_config.feed_alert_kinds(cfg)
    assert kinds["county-fire"] == frozenset({"working_fire"})
    assert kinds["muted"] == frozenset()  # disabled never cards


# --- MCP service -------------------------------------------------------------

def test_scanner_service_tools(tmp_path):
    store = Store(str(tmp_path / "scanner.db"))
    sid = store.add_segment("county-fire", T0, T0 + 20,
                            "Working fire on Rainier Avenue",
                            talkgroup="Fire Dispatch")
    store.add_event("county-fire", "working_fire", T0, sid,
                    "working fire", {"addresses": []})
    cfg = {"paths": {"data_dir": str(tmp_path)},
           "scanner": {"feeds": [{"id": "county-fire",
                                  "kind": "watch_dir",
                                  "name": "County Fire"}]}}
    from scanner.server import ScannerService
    svc = ScannerService(cfg)
    status = svc.status()
    assert status["store"] == {"segments": 1, "events": 1}
    assert status["feeds"][0]["feed_id"] == "county-fire"
    assert svc.search("Rainier")[0]["id"] == sid
    assert svc.events(kind="working_fire")[0]["segment_id"] == sid
    assert svc.talkgroups()[0]["talkgroup"] == "Fire Dispatch"
    tools = svc.tools()
    assert set(tools) == {"scanner_status", "scanner_feeds",
                          "scanner_talkgroups", "scanner_recent",
                          "scanner_events", "scanner_search",
                          "scanner_context"}


# --- overlay seam --------------------------------------------------------------

def test_overlay_feed_field_and_filtering(tmp_path):
    sys.path.insert(0, os.path.join(os.path.dirname(__file__),
                                    "..", "src"))
    from display import layered_feed
    card = {"id": "a1", "kind": "working_fire", "severity": "high",
            "feed": "county-fire", "talkgroup": "Fire Dispatch",
            "summary": "Working fire", "excerpt": "x",
            "at": T0, "expires": T0 + 600}
    feed = layered_feed.build_feed(
        {}, None, {"generated_at": time.time(), "aircraft": []},
        [], {}, {}, lambda lat, lon: (0, 0), "night", "test",
        layered_feed.page_palette({}), "/basemap-night.png",
        layered_feed.OSM_CREDIT, None, scanner_alerts=[card])
    assert feed["scanner_alerts"] == [card]
    page = open(os.path.join(os.path.dirname(__file__), "..",
                             "src", "display", "layered.html")).read()
    assert 'id="scanneralerts"' in page and "f.scanner_alerts" in page
    assert '#scanneralerts:empty { display:none; }' in page


def test_overlay_server_doc_validation(tmp_path):
    from display.layered_server import LayeredService
    cfg = {"paths": {"data_dir": str(tmp_path)},
           "home": {"lat": 47.5, "lon": -122.3},
           "scanner": {"alerts_out": "scanner-alerts.json"}}
    svc = LayeredService.__new__(LayeredService)
    svc.cfg = cfg
    # missing file -> valid empty state
    doc = svc.scanner_alerts_doc()
    assert doc["alerts"] == []
    # a live high card passes; expired and non-high are filtered
    now = time.time()
    (tmp_path / "scanner-alerts.json").write_text(json.dumps({
        "updated": now,
        "alerts": [
            {"id": "live", "kind": "working_fire",
             "severity": "high", "expires": now + 300},
            {"id": "old", "kind": "working_fire",
             "severity": "high", "expires": now - 5},
            {"id": "low", "kind": "search",
             "severity": "low", "expires": now + 300}]}))
    assert [a["id"] for a in svc.scanner_alerts()] == ["live"]
    # torn file -> empty state, never an exception
    (tmp_path / "scanner-alerts.json").write_text("{not json")
    assert svc.scanner_alerts_doc()["alerts"] == []
