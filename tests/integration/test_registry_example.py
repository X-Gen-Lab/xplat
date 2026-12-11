"""Rebuild both archived private releases from an empty working directory."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[2]
SAMPLE = ROOT / "docs/engineering/registry-example"
ARTIFACTS = ROOT / "engineering/records/registry"


class OfflineConsumer(unittest.TestCase):
    def test_publish_lock_restore_and_compile_each_release(self):
        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch)
            publishing = root / "publish"
            cache = root / "portable-cache"
            request = SAMPLE / "request.json"

            def registry(action, directory, *args):
                subprocess.run([sys.executable, ROOT / "engineering/scripts/registry.py", action,
                                "--registry", directory, *args], cwd=root, check=True)

            for version, label in (("1.0.0", "first"), ("1.1.0", "second")):
                lock = root / (label + ".lock")
                registry("publish", publishing, "--recipe", SAMPLE / version / "recipe.json")
                registry("lock", publishing, "--request", request, "--lock", lock)
                self.assertEqual(lock.read_bytes(), (ARTIFACTS / lock.name).read_bytes())

            # Restore from the distributed snapshot and cache independently of the publisher.
            for group in ("snapshots", "objects"):
                shutil.copytree(ARTIFACTS / "cache" / group, cache / group)
            shutil.rmtree(publishing)
            for label, version in (("first", "1.0.0"), ("second", "1.1.0")):
                target = root / version
                registry("restore", cache, "--lock", root / (label + ".lock"), "--dest", target)
                package = target / "sample.saturate"
                self.assertEqual(json.loads((package / "component.json").read_bytes())["version"],
                                 version)
                compiler = ["cc", "-std=c99", "-pedantic", "-Werror", "-I", package / "include"]
                if version == "1.1.0":
                    compiler.append("-DCHECK_ADD")
                exe = target / "consumer"
                subprocess.run([*compiler, SAMPLE / "consumer.c", "-o", exe], check=True)
                subprocess.run([exe], cwd=target, check=True)
