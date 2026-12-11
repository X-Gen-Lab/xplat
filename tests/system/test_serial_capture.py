"""Linux PTY subprocesses exercise the collector without attaching a board."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import pty
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[2]
CLI = ROOT / "engineering/scripts/serial_capture.py"
VECTORS = json.loads((ROOT / "tests/vectors/link-v1.json").read_bytes())["vectors"]


class SerialCaptureTests(unittest.TestCase):
    evidence_dir = None

    def save_synthetic(self, name):
        if self.evidence_dir is not None:
            report = json.loads(self.output.read_text())
            self.assertEqual(report["source"], "synthetic-pty")
            self.assertFalse(report["hil_qualified"])
            with (self.evidence_dir / name).open("xb") as copy:
                copy.write(self.output.read_bytes())

    @classmethod
    def setUpClass(cls):
        cls.build = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.build.cleanup)
        subprocess.run(["make", "-C", ROOT / "tests/device/runtime", "host", f"BUILD={cls.build.name}"],
                       check=True, stdout=subprocess.DEVNULL)
        cls.peer = Path(cls.build.name) / "linux-event-loop"

    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.folder = Path(scratch.name)
        self.config = self.folder / "fixture.json"
        self.output = self.folder / "capture.json"
        self.master, slave = pty.openpty()
        self.addCleanup(os.close, slave)
        self.addCleanup(self.close_master)
        self.fixture = {
            "schema": 1, "target": "linux-pty", "serial": "synthetic-board",
            "revision": "synthetic-rev", "probe": "synthetic-pty", "fixture": "synthetic-local",
            "device": os.ttyname(slave), "usb": None,
            "firmware": {"file": str(self.peer), "sha256": hashlib.sha256(self.peer.read_bytes()).hexdigest()},
        }

    def close_master(self):
        if self.master is not None:
            os.close(self.master)
            self.master = None

    def run_capture(self, peer=None, synthetic=True):
        self.config.write_text(json.dumps(self.fixture))
        args = [sys.executable, CLI, "--fixture", self.config, "--output", self.output,
                "--window-ms", "120", "--settle-ms", "5"]
        if synthetic:
            args.append("--synthetic-pty")
        if peer:
            process = subprocess.Popen(peer, stdin=self.master, stdout=self.master)
            self.close_master()
        try:
            result = subprocess.run(args, capture_output=True, text=True, timeout=6)
        finally:
            if peer:
                process.terminate()
                process.wait(timeout=2)
        return result

    def test_real_c_peer(self):
        result = self.run_capture([self.peer])
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(self.output.read_text())
        self.assertEqual(report["source"], "synthetic-pty")
        self.assertFalse(report["hil_qualified"])
        self.assertEqual(report["status"], "passed")
        self.assertEqual([c["status"] for c in report["cases"]], ["passed"] * 5)
        for case, vector in zip(report["cases"], VECTORS):
            sent = bytes.fromhex(vector["wire"]).hex()
            self.assertEqual(case["tx_hex"], sent)
            self.assertEqual(case["rx_hex"], sent if vector["payload"] is not None else "")
        self.assertEqual(report["firmware"]["sha256"], self.fixture["firmware"]["sha256"])
        self.save_synthetic("synthetic-pass.json")

    def test_erroneous_echo_of_bad_crc(self):
        result = self.run_capture([sys.executable, "-c",
                                   "import os\nwhile True: os.write(1, os.read(0, 64))"])
        self.assertEqual(result.returncode, 1)
        report = json.loads(self.output.read_text())
        self.assertEqual(report["status"], "failed")
        self.assertEqual(report["cases"][0]["rx_hex"], bytes.fromhex(VECTORS[0]["wire"]).hex())
        self.assertEqual([row["status"] for row in report["cases"]],
                         ["failed", "passed", "passed", "failed", "passed"])
        self.save_synthetic("synthetic-bad-crc-echo.json")

    def test_unplug_saves_partial_journal(self):
        result = self.run_capture([sys.executable, "-c", "import os; os.read(0, 1)"])
        self.assertEqual(result.returncode, 1)
        report = json.loads(self.output.read_text())
        self.assertTrue(report["cases"][0]["tx_hex"])
        self.assertEqual(report["cases"][0]["status"], "failed")
        self.assertEqual(report["cases"][1]["status"], "not-run")
        self.save_synthetic("synthetic-disconnect.json")

    def test_silent_peer_expires(self):
        result = self.run_capture([sys.executable, "-c", "import time; time.sleep(5)"])
        self.assertEqual(result.returncode, 1)
        report = json.loads(self.output.read_text())
        self.assertEqual(report["cases"][1]["status"], "failed")
        self.assertEqual(report["cases"][1]["rx_hex"], "")

    def test_preflight_hash_mismatch_writes_no_bytes(self):
        self.fixture["firmware"]["sha256"] = "0"*64
        result = self.run_capture()
        self.assertEqual(result.returncode, 1)
        report = json.loads(self.output.read_text())
        self.assertIn("digest mismatch", report["error"])
        self.assertTrue(all(not case["tx_hex"] for case in report["cases"]))

    def test_physical_mode_rejects_pty(self):
        self.fixture.update(target="avr", usb={"vendor_id":"0483","product_id":"374b",
                                               "serial":"synthetic-bridge","interface":"02"})
        result = self.run_capture(synthetic=False)
        self.assertEqual(result.returncode, 1)
        report = json.loads(self.output.read_text())
        self.assertFalse(report["hil_qualified"])
        self.assertTrue(all(not case["tx_hex"] for case in report["cases"]))

    def test_flood_hits_explicit_byte_bound(self):
        peer = [sys.executable, "-c", "import os; os.read(0, 64); "
                "os.write(1, b'x' * 6000); __import__('time').sleep(1)"]
        result = self.run_capture(peer)
        self.assertEqual(result.returncode, 1)
        report = json.loads(self.output.read_text())
        self.assertIn("RX capture limit", report["error"])
        self.assertEqual(report["cases"][0]["rx_hex"], "78" * 4096)

    def test_concurrent_output_reservation_is_preserved(self):
        reservation = self.output.with_name(self.output.name + ".lock")
        reservation.write_text("reserved")
        result = self.run_capture()
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(self.output.exists())
        self.assertEqual(reservation.read_text(), "reserved")

    def test_existing_evidence_is_preserved(self):
        self.output.write_text("original")
        result = self.run_capture()
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(self.output.read_text(), "original")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--save-synthetic-dir", type=Path)
    args, unittest_args = parser.parse_known_args()
    if args.save_synthetic_dir:
        args.save_synthetic_dir.mkdir(parents=True, exist_ok=True)
        SerialCaptureTests.evidence_dir = args.save_synthetic_dir
    unittest.main(argv=[sys.argv[0], *unittest_args])
