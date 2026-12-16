#!/usr/bin/env python3
"""test_alert_frames.py - fixture tests for alert_frames.py, the
alert-triggered map frame capture watcher (scanner/alert_frames.py).

Everything runs against a copied fixture tree in a temp dir
(fixture alerts.jsonl + fixture frame PNG); the live alerts
file and the live map frame are never touched. Covers:
a new alert capturing a frame plus its append-only index
record, a restart never re-capturing, first-start seeding
skipping history, the +90 s follow-up landing as its own
kind="followup" line (including across a restart inside the
window), a partial trailing line waiting for completion, a
missing frame source failing soft, and retention pruning
deleting the PNG while keeping the frames.jsonl record and
logging the prune to frames-pruned.jsonl. Run with:
    python3 -m unittest test_alert_frames
"""
import base64
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from scanner import alert_frames  # noqa: E402

T0 = 1797200000.0
# A real 1x1 transparent PNG, so fixture frames are valid PNGs.
PNG_BYTES = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk"
    "+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==")


def make_alert(alert_id="a1b2c3-1797200000", epoch=T0, **overrides):
    alert = {
        "id": alert_id,
        "at": "2026-12-13T22:13:20Z",
        "at_epoch": epoch,
        "hex": "a1b2c3",
        "callsign": "TEST123",
        "type": "B763",
        "origin": "KSEA",
        "destination": "KSDF",
        "distance_km": 21.96,
        "alt_ft": 8925,
        "reasons": ["widebody"],
        "text": "Cool flight: TEST123 (B763), KSEA to KSDF",
    }
    alert.update(overrides)
    return alert


class FixtureTree(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="alert-frames-test-")
        self.alerts_path = os.path.join(self.tmp, "alerts.jsonl")
        self.frame_src = os.path.join(self.tmp, "skywatch", "map.png")
        self.out_dir = os.path.join(self.tmp, "alert-frames")
        os.makedirs(os.path.dirname(self.frame_src))
        with open(self.frame_src, "wb") as fh:
            fh.write(PNG_BYTES)
        self.clock = [T0]
        self.logs = []

    def tearDown(self):
        import shutil
        shutil.rmtree(self.tmp, ignore_errors=True)

    def now(self):
        return self.clock[0]

    def watcher(self, **kwargs):
        kwargs.setdefault("followup_delay", 90)
        return alert_frames.FrameWatcher(
            alerts_path=self.alerts_path, frame_src=self.frame_src,
            out_dir=self.out_dir, now_fn=self.now,
            log_fn=self.logs.append, **kwargs)

    def append_alerts(self, *alerts, trailing_newline=True):
        with open(self.alerts_path, "a", encoding="utf-8") as fh:
            for alert in alerts:
                fh.write(json.dumps(alert))
                if trailing_newline:
                    fh.write("\n")

    def read_index(self):
        path = os.path.join(self.out_dir, "frames.jsonl")
        if not os.path.exists(path):
            return []
        with open(path, encoding="utf-8") as fh:
            return [json.loads(line) for line in fh if line.strip()]


class TestCapture(FixtureTree):
    def test_new_alert_captures_frame_and_record(self):
        self.append_alerts(make_alert(operator_display="ACME AIR"))
        w = self.watcher()
        # First poll seeds at EOF: the pre-existing alert above is
        # history, so capture it only if it arrives after seeding.
        w.poll_once()
        self.assertEqual(self.read_index(), [])
        self.append_alerts(make_alert("d4e5f6-1797200100", T0 + 100))
        written = w.poll_once()
        self.assertEqual(len(written), 1)
        record = written[0]
        self.assertEqual(record["alert_id"], "d4e5f6-1797200100")
        self.assertEqual(record["kind"], "alert")
        self.assertEqual(record["callsign"], "TEST123")
        self.assertEqual(record["reasons"], ["widebody"])
        self.assertEqual(record["distance_km"], 21.96)
        self.assertEqual(record["alt_ft"], 8925)
        self.assertIsNone(record["operator_display"])
        self.assertEqual(record["frame_file"], "d4e5f6-1797200100.png")
        self.assertEqual(record["captured_at_epoch"], T0)
        frame_path = os.path.join(self.out_dir, record["frame_file"])
        with open(frame_path, "rb") as fh:
            self.assertEqual(fh.read(), PNG_BYTES)
        # Index on disk matches what poll returned.
        self.assertEqual(self.read_index(), written)

    def test_operator_display_carried_when_present(self):
        w = self.watcher()
        w.poll_once()  # seed
        self.append_alerts(make_alert(operator_display="ACME AIR"))
        written = w.poll_once()
        self.assertEqual(written[0]["operator_display"], "ACME AIR")

    def test_restart_does_not_recapture(self):
        w = self.watcher()
        w.poll_once()  # seed
        self.append_alerts(make_alert())
        self.assertEqual(len(w.poll_once()), 1)
        # A fresh watcher on the same tree (service restart) must
        # resume from the persisted offset, not re-capture.
        w2 = self.watcher()
        self.assertEqual(w2.poll_once(), [])
        self.assertEqual(len(self.read_index()), 1)

    def test_partial_line_waits_for_completion(self):
        w = self.watcher()
        w.poll_once()  # seed
        self.append_alerts(make_alert(), trailing_newline=False)
        self.assertEqual(w.poll_once(), [])
        with open(self.alerts_path, "a", encoding="utf-8") as fh:
            fh.write("\n")
        self.assertEqual(len(w.poll_once()), 1)

    def test_missing_frame_source_fails_soft(self):
        w = self.watcher()
        w.poll_once()  # seed
        os.remove(self.frame_src)
        self.append_alerts(make_alert())
        # No exception, no record, and the alert is not retried as
        # a capture (offset still advances past it).
        self.assertEqual(w.poll_once(), [])
        self.assertEqual(self.read_index(), [])
        self.assertTrue(any("capture failed" in m for m in self.logs))


class TestPrioritySkip(FixtureTree):
    def test_low_priority_alert_is_not_captured(self):
        w = self.watcher()
        w.poll_once()  # seed
        self.append_alerts(make_alert(
            "lowp-1", priority="low",
            familiarity={"verdict": "regular", "passes_window": 9}))
        written = w.poll_once()
        self.assertEqual(written, [])
        self.assertEqual(self.read_index(), [])
        # no follow-up is pending either: advancing past the
        # follow-up delay captures nothing
        self.clock[0] += 200
        self.assertEqual(w.poll_once(), [])
        # and a later normal alert still captures
        self.append_alerts(make_alert("norm-1", T0 + 300,
                                      priority="normal"))
        written = w.poll_once()
        self.assertEqual(len(written), 1)
        self.assertEqual(written[0]["alert_id"], "norm-1")


class TestFollowup(FixtureTree):
    def test_followup_is_its_own_index_line(self):
        w = self.watcher()
        w.poll_once()  # seed
        self.append_alerts(make_alert())
        w.poll_once()
        self.clock[0] = T0 + 89
        self.assertEqual(w.poll_once(), [])
        self.clock[0] = T0 + 90
        written = w.poll_once()
        self.assertEqual(len(written), 1)
        record = written[0]
        self.assertEqual(record["kind"], "followup")
        self.assertEqual(record["alert_id"], "a1b2c3-1797200000")
        self.assertEqual(record["frame_file"],
                         "a1b2c3-1797200000_plus90.png")
        self.assertTrue(os.path.exists(
            os.path.join(self.out_dir, record["frame_file"])))
        kinds = [r["kind"] for r in self.read_index()]
        self.assertEqual(kinds, ["alert", "followup"])

    def test_followup_survives_restart_inside_window(self):
        w = self.watcher()
        w.poll_once()  # seed
        self.append_alerts(make_alert())
        w.poll_once()
        self.clock[0] = T0 + 120
        w2 = self.watcher()
        written = w2.poll_once()
        self.assertEqual(len(written), 1)
        self.assertEqual(written[0]["kind"], "followup")


class TestPrune(FixtureTree):
    def test_prune_deletes_png_keeps_record_logs_prune(self):
        w = self.watcher(retention_days=180)
        w.poll_once()  # seed
        self.append_alerts(make_alert())
        w.poll_once()
        frame_path = os.path.join(self.out_dir, "a1b2c3-1797200000.png")
        self.assertTrue(os.path.exists(frame_path))
        # Inside the window: nothing pruned.
        self.clock[0] = T0 + 179 * 86400
        self.assertEqual(w.prune(), 0)
        self.assertTrue(os.path.exists(frame_path))
        # Past the window: PNG gone, record kept, prune logged.
        self.clock[0] = T0 + 181 * 86400
        self.assertEqual(w.prune(), 1)
        self.assertFalse(os.path.exists(frame_path))
        self.assertEqual(len(self.read_index()), 1)
        pruned_path = os.path.join(self.out_dir, "frames-pruned.jsonl")
        with open(pruned_path, encoding="utf-8") as fh:
            entries = [json.loads(line) for line in fh if line.strip()]
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0]["frame_file"],
                         "a1b2c3-1797200000.png")
        self.assertEqual(entries[0]["kind"], "pruned")
        # A second prune is a no-op (already pruned).
        self.assertEqual(w.prune(), 0)


if __name__ == "__main__":
    unittest.main()
