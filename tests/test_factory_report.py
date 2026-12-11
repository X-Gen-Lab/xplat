import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
AVR = "atmega328p-16mhz-ref"


class BatchReports(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.work = Path(temp.name)
        self.db = self.work / "work.sqlite"
        self.call("order", "--order", "A1", "--target", "sensor", "--batch", "A")
        self.call("order", "--order", "A2", "--target", "sensor", "--batch", "A")
        self.call("order", "--order", "B1", "--target", "sensor", "--batch", "B")

    def call(self, *args, status=0):
        command = [sys.executable, str(ROOT / "engineering/scripts/factory.py"), "--db", str(self.db), *map(str, args)]
        result = subprocess.run(command, capture_output=True, text=True)
        self.assertEqual(result.returncode, status, (result.stdout, result.stderr))
        return json.loads(result.stdout) if status == 0 else result.stderr

    def unit(self, serial, order="A1", revision="contract-v1"):
        device = self.work / serial
        self.call("device-init", "--device", device, "--board", AVR, "--revision", revision)
        return ["--order", order, "--serial", serial, "--device", device]

    def report(self, *extra):
        return self.call("report", "--batch", "A", *extra)

    def test_empty_and_missing_batch(self):
        r = self.report()
        self.assertIsNone(r["first_pass_yield"]["ratio"])
        self.assertEqual(r["sample"]["status"], "minimum_unspecified")
        self.assertEqual(r["g0_thresholds"], "not_verified")
        self.assertEqual(r["counts"]["started_units"], 0)
        self.assertEqual(self.report("--model-min-samples", "1")["sample"]["status"], "insufficient")
        self.assertIn("unknown batch", self.call("report", "--batch", "unknown", status=1))

    def test_multiple_orders_and_distinct_outcomes(self):
        self.call("run", *self.unit("pass"))
        self.call("run", *self.unit("other-batch", "B1"))
        repaired = self.unit("repaired", "A2")
        mode = self.work / "repaired/loopback-mode"
        mode.write_text("disconnected")
        self.call("run", *repaired, status=1)
        mode.write_text("connected")
        self.call("run", *repaired, "--retry")
        failed = self.unit("failed")
        (self.work / "failed/loopback-mode").write_text("disconnected")
        self.call("run", *failed, status=1)
        self.call("run", *self.unit("pending"), "--power-cut", "after-first-write", status=75)
        restored = self.unit("restored")
        self.call("run", *restored, "--power-cut", "after-readback", status=75)
        self.call("rollback", *restored)
        self.call("run", *self.unit("rejected", revision="wrong"), status=1)
        r = self.report("--model-min-samples", "4")
        self.assertEqual(r["first_pass_yield"], {"passed_first_time": 1, "measured_units": 3, "ratio": 1 / 3})
        self.assertEqual(r["counts"], {"started_units": 5, "passed_now": 2, "failed_now": 1, "in_progress_now": 1,
                                        "rolled_back_now": 1, "no_test_result_yet": 2, "reworked_units": 1,
                                        "rework_attempts": 1, "refused_attempts": 1})
        self.assertEqual(r["sample"]["status"], "insufficient")
        self.assertEqual(self.report("--model-min-samples", "3")["sample"]["status"], "model_minimum_observed")
        self.assertEqual(r["production_qualification"], "directory_model_only")
        by_serial = {row["serial"]: row for row in r["units"]}
        self.assertIsNone(by_serial["restored"]["accepted_images"])
        self.assertIsNone(by_serial["failed"]["accepted_images"])
        self.assertEqual(len(by_serial["repaired"]["accepted_images"]["app"]), 64)
        self.assertEqual(by_serial["repaired"]["order_id"], "A2")
        self.assertEqual(by_serial["repaired"]["first_test"]["result"], "failed")
        self.assertGreaterEqual(by_serial["pass"]["wall_seconds_to_current_pass"], 0)
        self.assertIsNone(by_serial["pending"]["last_pass_utc"])
        self.assertEqual({o["order_id"] for o in r["orders"]}, {"A1", "A2"})

    def test_rechecked_failure_preserves_first_pass_but_revokes_current_acceptance(self):
        args = self.unit("device")
        self.call("run", *args)
        (self.work / "device/fw-app.bin").write_bytes(b"corrupted")
        self.call("run", *args, status=1)
        r = self.report()
        self.assertEqual(r["first_pass_yield"]["ratio"], 1)
        self.assertEqual(r["counts"]["passed_now"], 0)
        self.assertIsNotNone(r["units"][0]["last_pass_utc"])
        self.assertIsNone(r["units"][0]["accepted_images"])

    def test_interrupted_first_run_is_not_an_uninterrupted_pass(self):
        args = self.unit("continued")
        self.call("run", *args, "--power-cut", "after-first-write", status=75)
        self.call("run", *args)
        r = self.report()
        self.assertEqual(r["counts"]["passed_now"], 1)
        self.assertEqual(r["first_pass_yield"]["ratio"], 0)
        self.assertEqual(r["units"][0]["first_test"]["result"], "passed")
        self.assertFalse(r["units"][0]["first_test"]["uninterrupted"])

    def test_reservation_power_cut_is_a_durable_attempt(self):
        args = self.unit("at-reservation")
        self.call("run", *args, "--power-cut", "after-reservation", status=75)
        state = self.call("status", "--serial", "at-reservation")
        self.assertEqual([e["event"] for e in state["events"]], ["reserved", "run"])
        self.assertFalse((self.work / "at-reservation/fw-app.bin").exists())
        self.call("run", *args)
        report = self.report()
        unit = report["units"][0]
        self.assertEqual((unit["run_count"], unit["minimum_resumes"]), (2, 1))
        self.assertFalse(unit["first_test"]["uninterrupted"])
        self.assertEqual(report["first_pass_yield"]["ratio"], 0)

    def test_dangling_old_reservation_is_recovered_without_guessing_a_timestamp(self):
        args = self.unit("old-gap")
        self.call("run", *args, "--power-cut", "after-reservation", status=75)
        # The old writer had committed the reservation alone at this boundary.
        with sqlite3.connect(self.db) as db:
            db.execute("DELETE FROM events WHERE event='run' AND serial='old-gap'")
        self.call("run", *args)
        state = self.call("status", "--serial", "old-gap")
        self.assertEqual([e["event"] for e in state["events"]][:3],
                         ["reserved", "legacy_attempt_gap", "run"])
        report = self.report()
        self.assertEqual(report["units"][0]["minimum_resumes"], 1)
        self.assertEqual(report["first_pass_yield"]["ratio"], 0)

    def test_legacy_completed_pass_has_only_a_yield_interval(self):
        self.call("run", *self.unit("old-complete"))
        with sqlite3.connect(self.db) as db:
            db.execute("UPDATE events SET detail='starting at reserved' WHERE event='run' AND serial='old-complete'")
        self.call("run", *self.unit("new-complete"))
        r = self.report()
        self.assertIsNone(r["first_pass_yield"]["ratio"])
        self.assertEqual(r["first_pass_yield_bounds"], {"legacy_indeterminate": 1, "minimum": 0.5, "maximum": 1.0})
        old = next(u for u in r["units"] if u["serial"] == "old-complete")
        self.assertIsNone(old["first_test"]["uninterrupted"])
        self.assertEqual(old["outcome"], "passed")
