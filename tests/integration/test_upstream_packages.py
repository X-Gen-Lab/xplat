"""Source integrity, registry restore and public-key verification at the consumer boundary."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from engineering.scripts import ecosystem
from xplat_engine.catalog import registry


class UpstreamPackageTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.src = self.root / "repo"
        self.src.mkdir()
        (self.src / "LICENSE").write_text("example notice\n")
        (self.src / "lib.h").write_text("int get_value(void);\n")
        subprocess.run(["git", "init", "-q", self.src], check=True)
        subprocess.run(["git", "-C", self.src, "add", "."], check=True)
        subprocess.run(["git", "-C", self.src, "-c", "user.name=fixture", "-c",
                        "user.email=fixture@example.invalid", "commit", "-qm", "version"], check=True)
        self.commit = subprocess.check_output(["git", "-C", self.src, "rev-parse", "HEAD"],
                                              text=True).strip()
        files = {name: {"path": name, "sha256": hashlib.sha256(
            (self.src / name).read_bytes()).hexdigest()} for name in ("LICENSE", "lib.h")}
        self.spec = {"repository": "example/test", "commit": self.commit, "upstream_version": "v1",
                     "version": "0.3.0", "license": "MIT", "notice": "LICENSE", "files": files,
                     "module": {"sources": [], "headers": ["lib.h"], "include_dirs": []}}
        self.cache = self.root / "cache"

    def test_source_pins_and_offline_restore(self):
        ecosystem.cache_package("consumer.lib", self.spec, self.cache, self.src)
        request = self.root / "request.json"
        request.write_text(json.dumps({"schema": 1, "name": "consumer", "dependencies":
                                      {"consumer.lib": "0.3.0"}}))
        lock = self.root / "components.lock"
        registry.lock_request(self.cache, request, lock)
        self.src.rename(self.root / "removed")
        registry.restore(self.cache, lock, self.root / "vendor")
        pkg = self.root / "vendor/consumer.lib"
        self.assertEqual((pkg / "LICENSE").read_text(), "example notice\n")
        self.assertEqual(json.loads((pkg / "module.json").read_text())["headers"], ["lib.h"])
        self.assertEqual(json.loads((pkg / "source.json").read_text())["commit"], self.commit)

    def test_bad_hash_and_missing_license_prevent_import(self):
        self.spec["files"]["lib.h"]["sha256"] = "0" * 64
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            ecosystem.cache_package("consumer.lib", self.spec, self.cache, self.src)
        self.assertFalse(self.cache.exists())
        self.spec["notice"] = "MISSING"
        with self.assertRaisesRegex(ValueError, "notice"):
            ecosystem.cache_package("consumer.lib", self.spec, self.cache, self.src)

    def test_source_only_package_reports_rights_before_release_import(self):
        self.spec.update(license="NOASSERTION", notice=None)
        with self.assertRaisesRegex(ValueError, "NOASSERTION"):
            ecosystem.cache_package("consumer.lib", self.spec, self.cache, self.src, distribute=True)

    def test_rejects_unpinned_artifact_verifier(self):
        vendor = self.root / "vendor/universalboot.image"
        vendor.mkdir(parents=True)
        (vendor / "uff_image.py").write_text("raise RuntimeError('unexpected execution')\n")
        dest = self.root / "receipt.json"
        dest.write_text("last-good")
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            ecosystem.verify_image(vendor.parent, self.root / "image", self.root / "key", dest)
        self.assertEqual(dest.read_text(), "last-good")


if __name__ == "__main__":
    unittest.main()
