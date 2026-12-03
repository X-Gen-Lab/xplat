"""Command-line contract tests for project input and archive integrity."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import zipfile


ROOT = Path(__file__).resolve().parents[1]


class CliTest(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.base = Path(scratch.name)
        self.project = self.base / "project.json"
        self.out = self.base / "out"
        self.config = json.loads((ROOT / "examples/host.json").read_text())

    def invoke(self, *commands):
        self.project.write_text(json.dumps(self.config))
        return subprocess.run([sys.executable, str(ROOT / "xplat.py"), *commands,
                               "--project", str(self.project), "--out-dir", str(self.out)],
                              text=True, capture_output=True)

    def rejected(self, reason):
        result = self.invoke("configure")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(reason, result.stderr)
        self.assertFalse((self.out / "platform.lock").exists())

    def test_reject_target(self):
        self.config["target"]["arch"] = "avr"
        self.rejected("unsupported target")

    def test_reject_missing_capability(self):
        self.config["requires"].append("os.thread")
        self.rejected("unsatisfied capability: os.thread")

    def test_reject_provider(self):
        self.config["providers"]["checksum.crc16"] = "crc.hardware"
        self.rejected("unsupported provider")

    def test_conflict_explains_both_owners(self):
        self.config["claims"].append({"resource": "stdio.stdout", "owner": "logger"})
        self.rejected("exclusive resource conflict: stdio.stdout: frame.demo / logger")

    def test_reject_unknown_field(self):
        self.config["targte"] = self.config["target"]
        self.rejected("unknown ['targte']")

    def test_lock_drift_preserves_original(self):
        result = self.invoke("configure")
        self.assertEqual(result.returncode, 0, result.stderr)
        lock = self.out / "platform.lock"
        before = lock.read_bytes()
        self.config["name"] = "other-demo"
        result = self.invoke("configure", "--locked")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("inputs changed", result.stderr)
        self.assertEqual(lock.read_bytes(), before)

    def test_package_evidence_and_determinism(self):
        result = self.invoke("package")
        self.assertEqual(result.returncode, 0, result.stderr)
        package = self.out / "host-demo.zip"
        original = package.read_bytes()
        with zipfile.ZipFile(package) as archive:
            self.assertIsNone(archive.testzip())
            manifest = json.loads(archive.read("manifest.json"))
            for name, digest in manifest["sha256"].items():
                self.assertEqual(hashlib.sha256(archive.read(name)).hexdigest(), digest)
                self.assertEqual(archive.read(name), (self.out / name).read_bytes())
        result = self.invoke("package", "--locked")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(package.read_bytes(), original)


if __name__ == "__main__":
    unittest.main()
