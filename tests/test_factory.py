import hashlib
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "engineering/scripts/factory.py"
AVR = "atmega328p-16mhz-ref"
EXPECTED = hashlib.sha256((ROOT / "engineering/records/avr/link-echo.hex").read_bytes()).hexdigest()


class FactoryTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.work = Path(temp.name)
        self.db = self.work / "work.sqlite"
        self.device = self.work / "unit"
        self.call("order", "--order", "trial", "--batch", "lot-A", "--target", "sensor")
        self.init(self.device)

    def cmd(self, *args):
        return [sys.executable, str(CLI), "--db", str(self.db), *map(str, args)]

    def call(self, *args, expect=0):
        result = subprocess.run(self.cmd(*args), capture_output=True, text=True)
        self.assertEqual(result.returncode, expect, (result.stdout, result.stderr))
        return json.loads(result.stdout) if result.returncode == 0 else result.stderr

    def init(self, path, rev="contract-v1"):
        self.call("device-init", "--device", path, "--board", AVR, "--revision", rev)

    def process(self, *extra, expect=0):
        return self.call("run", "--device", self.device, "--order", "trial", "--serial", "S001",
                         *extra, expect=expect)

    def status(self):
        return self.call("status", "--serial", "S001")

    def test_crash_resume_matches_real_image_and_preserves_history(self):
        self.process("--power-cut", "after-first-write", expect=75)
        self.assertEqual(self.status()["stage"], "reserved")
        self.assertEqual(hashlib.sha256((self.device / "fw-app.bin").read_bytes()).hexdigest(), EXPECTED)
        self.process("--power-cut", "after-readback", expect=75)
        self.assertEqual(self.status()["stage"], "written")
        self.assertEqual(self.process()["stage"], "passed")
        first = self.status()
        self.assertEqual(first["images"]["app"], EXPECTED)
        self.assertEqual(first["batch"], "lot-A")
        self.assertEqual(self.process(), first)
        self.assertEqual(sum(e["event"] == "passed" for e in first["events"]), 1)

    def test_bad_target_and_duplicate_identity(self):
        wrong = self.work / "wrong"
        self.init(wrong, rev="other")
        self.assertIn("target", self.call("run", "--order", "trial", "--device", wrong,
                                        "--serial", "S001", expect=1))
        self.process()
        other = self.work / "other"
        self.init(other)
        self.assertIn("identity", self.call("run", "--device", other, "--order", "trial", "--serial", "S001", expect=1))
        self.assertIn("identity", self.call("run", "--device", self.device, "--order", "trial", "--serial", "OTHER", expect=1))
        self.assertEqual(len(self.call("refusals", "--order", "trial")), 3)
        self.assertIn("immutable", self.call("order", "--order", "trial", "--batch", "different", "--target", "sensor", expect=1))

    def test_failed_functional_test_and_readback_require_explicit_retry(self):
        (self.device / "loopback-mode").write_text("disconnected")
        self.assertIn("functional", self.process(expect=1))
        self.assertTrue(self.status()["failed"])
        (self.device / "loopback-mode").write_text("connected")
        self.assertIn("retry", self.process(expect=1))
        self.assertEqual(self.process("--retry")["stage"], "passed")
        (self.device / "fw-app.bin").write_bytes(b"bad")
        self.assertIn("readback", self.process(expect=1))
        self.assertEqual(self.process("--retry")["stage"], "passed")
        self.assertEqual(sum(e["event"] == "failed" for e in self.status()["events"]), 2)

    def test_concurrent_workers_do_not_duplicate_qualification(self):
        args = self.cmd("run", "--order", "trial", "--device", self.device, "--serial", "S001")
        workers = [subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE) for _ in range(3)]
        for worker in workers:
            out, err = worker.communicate(timeout=10)
            self.assertEqual(worker.returncode, 0, err)
            self.assertEqual(json.loads(out)["stage"], "passed")
        self.assertEqual(sum(e["event"] == "passed" for e in self.status()["events"]), 1)

    def test_two_devices_cannot_claim_same_serial_concurrently(self):
        other = self.work / "competing"
        self.init(other)
        workers = [
            subprocess.Popen(self.cmd("run", "--order", "trial", "--device", directory, "--serial", "S001"),
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            for directory in (self.device, other)
        ]
        for worker in workers:
            worker.communicate(timeout=10)
        self.assertEqual(sorted(worker.returncode for worker in workers), [0, 1])
        self.assertEqual(len(self.call("refusals", "--order", "trial")), 1)
        self.assertEqual(sum((directory / "fw-app.bin").exists() for directory in (self.device, other)), 1)

    def test_rollback_after_crash_preserves_identity_and_original_contents(self):
        (self.device / "fw-app.bin").write_bytes(b"previous test image")
        self.process("--power-cut", "after-first-write", expect=75)
        args = ["rollback", "--order", "trial", "--serial", "S001", "--device", self.device]
        self.call(*args, "--power-cut", "during-rollback", expect=75)
        self.assertEqual(self.status()["stage"], "rolling_back")
        self.assertIn("rollback", self.process(expect=1))
        self.assertEqual(self.call(*args)["outcome"], "rolled_back")
        self.assertEqual((self.device / "fw-app.bin").read_bytes(), b"previous test image")
        self.assertIn("retry", self.process(expect=1))
        self.assertEqual(self.process("--retry")["outcome"], "passed")
        self.assertIn("cannot be rolled back", self.call(*args, expect=1))

    def test_order_snapshots_all_roles_and_checks_db_content(self):
        self.call("order", "--order", "native", "--batch", "lot-A", "--target", "gateway")
        gateway = self.work / "native"
        self.call("device-init", "--device", gateway, "--board", "esp32-s3-devkitc-1", "--revision", "contract-v1")
        args = ["run", "--device", gateway, "--order", "native", "--serial", "S3-01"]
        self.call(*args, "--power-cut", "after-first-write", expect=75)
        self.assertEqual(len(list(gateway.glob("fw-*.bin"))), 1)
        status = self.call(*args)
        self.assertEqual(set(status["images"]), {"app", "bootloader", "partition-table"})
        with sqlite3.connect(self.db) as db:
            db.execute("UPDATE images SET data=? WHERE order_id='trial'", (b"damaged",))
        self.assertIn("snapshot", self.process(expect=1))


if __name__ == "__main__":
    unittest.main()
