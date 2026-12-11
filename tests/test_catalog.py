"""Host resolver integration tests using isolated, editable manifest snapshots."""
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
HOST = Path("platform/contracts/host-v1.json")
APP = Path("platform/components/frame.demo/component.json")


class HostCatalogTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        shutil.copy2(ROOT / "xplat.py", self.root)
        for directory in ("contracts", "components", "sdk"):
            shutil.copytree(ROOT / directory, self.root / directory,
                            ignore=shutil.ignore_patterns("build", "__pycache__"))
        self.project = self.root / "project.json"
        shutil.copy2(ROOT / "examples/host.json", self.project)
        self.out = self.root / "out"
        self.lock = self.out / "platform.lock"

    def configure(self, locked=False):
        command = [sys.executable, self.root / "xplat.py", "configure",
                   "--project", self.project, "--out-dir", self.out]
        if locked:
            command.append("--locked")
        return subprocess.run(command, capture_output=True, text=True)

    def edit(self, path, modify):
        target = self.root / path
        data = json.loads(target.read_text())
        modify(data)
        target.write_text(json.dumps(data))

    def assert_rejected(self, message):
        result = self.configure()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(message, result.stderr)
        self.assertFalse(self.lock.exists())

    def test_implicit_dependencies_and_versions(self):
        self.edit(self.project, lambda p: p.update(requires=[], providers={}))
        result = self.configure()
        self.assertEqual(result.returncode, 0, result.stderr)
        lock = json.loads(self.lock.read_text())
        self.assertEqual(lock["format"], 2)
        resolution = lock["resolution"]
        self.assertEqual(resolution["providers"], {"checksum.crc16": "crc.bitwise",
                                                  "host.console": "libc.stdio"})
        self.assertEqual(resolution["components"], {"frame.demo": "0.1.0"})
        self.assertEqual(resolution["provider_versions"], {"crc.bitwise": "1.0.0",
                                                          "libc.stdio": "1.0.0"})
        self.assertEqual(resolution["contract_majors"], {"checksum.crc16": 1, "host.console": 1})
        self.assertEqual(lock["metadata_sha256"], {
            p.as_posix(): hashlib.sha256((self.root / p).read_bytes()).hexdigest()
            for p in [APP, HOST]
        })

    def test_raw_metadata_drift_preserves_lock(self):
        result = self.configure()
        self.assertEqual(result.returncode, 0, result.stderr)
        original = self.lock.read_bytes()
        for path in (APP, HOST):
            with self.subTest(path=path):
                target = self.root / path
                before = target.read_bytes()
                target.write_bytes(before + b"\n")
                result = self.configure(locked=True)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("inputs changed", result.stderr)
                self.assertEqual(self.lock.read_bytes(), original)
                target.write_bytes(before)

    def test_incompatible_component_contract(self):
        self.edit(APP, lambda c: c["requires"].update({"checksum.crc16": 2}))
        self.assert_rejected("incompatible required contract")

    def test_missing_compiled_provider(self):
        self.edit(HOST, lambda c: c["providers"].pop("crc.bitwise"))
        self.assert_rejected("unsatisfied capability: checksum.crc16")

    def test_ambiguous_compiled_provider(self):
        self.edit(HOST, lambda c: c["providers"].update({"also.crc": c["providers"]["crc.bitwise"]}))
        self.assert_rejected("multiple build-time providers")

    def test_provider_major_mismatch(self):
        self.edit(HOST, lambda c: c["providers"]["crc.bitwise"].update(contract_major=2))
        self.assert_rejected("incompatible provider contract")

    def test_reject_unversioned_component(self):
        self.edit(APP, lambda c: c.update(version="latest"))
        self.assert_rejected("major.minor.patch")

    def test_missing_binding_source(self):
        self.edit(HOST, lambda c: c["providers"]["crc.bitwise"].update(binding_source="sdk/absent.c"))
        self.assert_rejected("missing or noncanonical SDK binding_source")

    def test_duplicate_json_key_in_manifest(self):
        path = self.root / APP
        path.write_bytes(path.read_bytes().replace(b'"schema": 1,', b'"schema": 1, "schema": 1,'))
        self.assert_rejected("duplicate JSON key: schema")

    def test_schema_revision_mismatch(self):
        self.edit(APP, lambda c: c.update(schema=2))
        self.assert_rejected("unsupported manifest schema")

    def test_component_resource_must_exist(self):
        self.edit(APP, lambda c: c["exclusive_resources"].append("missing.stdout"))
        self.assert_rejected("claims an unknown exclusive resource")


if __name__ == "__main__":
    unittest.main()
