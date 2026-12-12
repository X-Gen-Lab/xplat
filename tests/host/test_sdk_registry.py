"""Exercise the public SDK registry and its refusal paths from outside the checkout."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[2]


class SdkRegistryTests(unittest.TestCase):
    def setUp(self):
        parent = tempfile.TemporaryDirectory()
        self.addCleanup(parent.cleanup)
        self.work = Path(parent.name)
        self.home = self.work / "registry"
        self.env = dict(os.environ, XPLAT_SDK_HOME=str(self.home))

    def invoke(self, *args, success=True):
        result = subprocess.run([sys.executable, ROOT / "xplat.py", *args], cwd=self.work, env=self.env,
                                text=True, capture_output=True)
        self.assertEqual(result.returncode == 0, success, result.stderr)
        self.assertNotIn("Traceback", result.stderr)
        return result

    def test_catalog_lists_exact_pins_and_missing_install_never_falls_back(self):
        items = json.loads(self.invoke("sdk", "list").stdout)
        releases = {item["name"]: item for item in items}
        self.assertEqual(set(releases), {"esp-idf@5.4.2", "esp-idf@5.5.6", "zephyr@4.2.0"})
        self.assertFalse(any(item["installed"] for item in items))
        for name, target in (("esp-idf@5.4.2", "esp32s3-idf"), ("zephyr@4.2.0", "zephyr-native")):
            config = json.loads((ROOT / "platform/targets" / (target + ".json")).read_text())["config"]
            self.assertEqual(releases[name]["commit"], config["sdk_commit"])
            error = self.invoke("doctor", "--target", target, success=False)
            self.assertIn("missing registered", error.stderr)
        self.assertFalse(self.home.exists())

    def test_failed_copy_does_not_register_and_unknown_versions_are_rejected(self):
        release = "esp-idf@5.5.6"
        source = self.work / "broken"
        (source / "venv/bin").mkdir(parents=True)
        (source / "venv/bin/python").touch()
        failed = self.invoke("sdk", "install", release, "--from", source, success=False)
        self.assertIn("checkout or virtual environment", failed.stderr)
        self.assertFalse(list(self.home.glob("esp-idf*")))
        self.assertTrue((source / "venv/bin/python").exists())
        self.invoke("sdk", "install", "esp-idf@latest", "--from", source, success=False)

    def test_corrupt_registration_is_refused_by_inspect_and_consumer(self):
        self.home.mkdir()
        record = self.home / "esp-idf@5.4.2.json"
        record.write_text(json.dumps(dict(schema=1, root=str(self.work), identity={}, sha256="0" * 64)))
        for args in (("sdk", "inspect", "esp-idf@5.4.2"), ("doctor", "--target", "esp32s3-idf")):
            self.assertIn("digest or release changed", self.invoke(*args, success=False).stderr)

    def test_missing_cache_stops_before_extracting_the_runtime(self):
        runtime = self.work / "runtime"
        result = subprocess.run([sys.executable, ROOT / "engineering/ci/ci/prepare-idf55.py", "restore",
                                 "--cache", self.work / "cache", "--runtime", runtime],
                                cwd=self.work, text=True, capture_output=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("missing or changed offline SDK input", result.stderr)
        self.assertFalse(runtime.exists())
