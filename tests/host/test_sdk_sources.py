"""Public offline registry checks using a small local source package, never a target qualification."""
from io import BytesIO
import json
import os
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch

from xplat_engine.infrastructure.files import encoded, file_hash, sha
from xplat_engine.model.native_sdk import source_sdk
from xplat_engine.model.sdk_manifest import CATALOG, read_catalog


ROOT = Path(__file__).resolve().parents[2]
SDK = "vendor-core@1.2.3"


class SourceSdkTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        self.cache = self.root / "cache"
        self.cache.mkdir()
        self.home = self.root / "home"
        self.platform = self.root / "bundle"
        (self.platform / CATALOG).parent.mkdir(parents=True)
        (self.platform / "platform/profiles").mkdir()
        (self.platform / "platform/profiles/host.json").write_text("{}")
        (self.platform / "platform/targets").mkdir()
        (self.platform / "VERSION").write_bytes((ROOT / "VERSION").read_bytes())
        self.env = dict(os.environ, XPLAT_ROOT=str(self.platform), XPLAT_SDK_HOME=str(self.home))
        self.files = {"Include/version.h": b"#define SDK_VERSION 123\n", "LICENSE": b"Example license\n"}
        self.archive = self.make_archive()
        package = {
            "source": "https://example.invalid/tar.gz/" + "b" * 40, "commit": "b" * 40, "version": "1.0.0",
            "sha256": file_hash(self.archive), "paths": ["Include"],
            "tree_sha256": sha(encoded({name: sha(value) for name, value in self.files.items()})),
            "license": {"file": "LICENSE", "spdx": "NOASSERTION", "sha256": sha(self.files["LICENSE"])},
        }
        release = {"source": "https://example.invalid/core.git", "adapter": "source", "commit": "a" * 40,
                   "targets": ["part-a"], "components": {"core": {"package": "vendor", "depends": []}}}
        self.data = {"schema": 1, "packages": {"vendor": package}, "releases": {SDK: release}}
        self.update()

    def update(self):
        (self.platform / CATALOG).write_bytes(encoded(self.data))

    def make_archive(self, extra=None):
        draft = self.cache / "draft"
        with tarfile.open(draft, "w:gz") as archive:
            for name, data in {**self.files, "unselected/main.c": b""}.items():
                member = tarfile.TarInfo("package/" + name)
                member.size = len(data)
                archive.addfile(member, BytesIO(data))
            if extra is not None:
                archive.addfile(extra)
        return draft.rename(self.cache / (file_hash(draft) + ".tar.gz"))

    def cli(self, *args, error=None):
        result = subprocess.run([sys.executable, ROOT / "xplat.py", "sdk", *args], env=self.env, cwd=self.root,
                                capture_output=True, text=True, timeout=20)
        self.assertNotIn("Traceback", result.stderr)
        if error:
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(error, result.stderr)
        else:
            self.assertEqual(result.returncode, 0, result.stderr)
            return json.loads(result.stdout)

    def install(self, *args, error=None):
        return self.cli("install", SDK, "--cache", self.cache, "--offline", *args, error=error)

    def test_offline_identity_and_repair_across_distinct_roots(self):
        report = self.install()
        root = Path(report["root"])
        self.assertFalse((root / "core/unselected").exists())
        self.assertEqual(self.cli("verify", SDK), self.cli("inspect", SDK))
        with patch.dict(os.environ, self.env):
            selected, identity = source_sdk(SDK)
            self.assertEqual(root, selected)
            self.assertEqual(report["sha256"], identity["sha256"])
            self.assertNotIn(str(self.home), json.dumps(identity))
        header = root / "core/Include/version.h"
        header.write_bytes(b"changed")
        self.cli("verify", SDK, error="SDK contents changed")
        self.assertEqual(self.cli("list")[0]["status"], "invalid")
        restored = self.install("--repair")
        self.assertNotEqual(restored["root"], report["root"])
        self.assertEqual(restored["sha256"], report["sha256"])
        self.assertEqual(header.read_bytes(), b"changed")
        fresh = Path(restored["root"])
        (fresh / "core/LICENSE").write_bytes(b"changed")
        self.cli("verify", SDK, error="license changed")
        (fresh / "core/LICENSE").write_bytes(self.files["LICENSE"])
        (fresh / "core/extra.h").touch()
        self.cli("verify", SDK, error="SDK contents changed")
        (fresh / "core/extra.h").unlink()
        (fresh / "core/extra.h").symlink_to(header)
        self.cli("verify", SDK, error="linked SDK input")

    def test_interrupted_restore_preserves_previous_registration(self):
        previous = self.install()
        self.archive.write_bytes(b"truncated")
        self.install("--repair", error="changed SDK cache file")
        self.assertEqual(self.cli("verify", SDK)["sha256"], previous["sha256"])
        self.archive.unlink()
        self.install("--repair", error="missing offline SDK input")
        self.assertEqual(self.cli("verify", SDK)["root"], previous["root"])
        self.assertEqual([p for p in self.home.iterdir() if p.is_dir()], [Path(previous["root"])])

    def test_version_location_and_graph_drift(self):
        self.install()
        self.cli("verify", "vendor-core@latest", error="unknown SDK release")
        self.cli("install", SDK, "--from", self.cache, error="use --cache")
        self.data["packages"]["vendor"]["version"] = "1.0.1"
        self.update()
        self.cli("verify", SDK, error="digest or release changed")
        self.data["releases"][SDK]["components"]["core"]["depends"] = ["bad"]
        self.update()
        self.cli("list", error="missing SDK dependency")
        self.data["releases"][SDK]["components"]["core"]["depends"] = ["core"]
        self.update()
        self.cli("list", error="cyclic SDK dependency")
        self.data["packages"]["vendor"]["paths"] = ["../hidden"]
        self.update()
        self.cli("list", error="invalid package path")

    def test_refuse_invalid_archive_members_and_unexpected_file_closure(self):
        link = tarfile.TarInfo("package/Include/link.h")
        link.type = tarfile.SYMTYPE
        link.linkname = "version.h"
        for entry, message in [(link, "regular SDK file"), (tarfile.TarInfo("package/../leak"), "invalid SDK member"),
                               (tarfile.TarInfo("package/Include/extra.h"), "SDK contents changed")]:
            self.data["packages"]["vendor"]["sha256"] = file_hash(self.make_archive(entry))
            self.update()
            self.install(error=message)
            self.assertFalse(list(self.home.glob(SDK + "*")))
            self.assertFalse((self.home / "leak").exists())

    def test_official_source_releases_refuse_incomplete_or_corrupt_cache(self):
        self.env.pop("XPLAT_ROOT")
        for name, record in read_catalog(ROOT).items():
            if record["adapter"] == "source":
                with self.subTest(release=name):
                    package = next(iter(record["components"].values()))
                    entry = self.cache / (package["sha256"] + ".tar.gz")
                    self.cli("install", name, "--cache", self.cache, "--offline", error="missing offline SDK input")
                    entry.write_bytes(b"corrupt")
                    self.cli("install", name, "--cache", self.cache, "--offline", error="changed SDK cache file")
                    self.assertFalse((self.home / (name + ".json")).exists())
                    entry.unlink()
