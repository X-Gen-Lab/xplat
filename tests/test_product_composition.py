"""An external product consumes frozen target builds and verifies the published package."""
import hashlib
import json
import shutil
import subprocess
import sys
from pathlib import Path
import tempfile
import unittest
import zipfile

from xplat_engine.product import action, load_product

ROOT = Path(__file__).resolve().parents[1]


class ProductCompositionTests(unittest.TestCase):
    def setUp(self):
        self.work = tempfile.TemporaryDirectory()
        self.addCleanup(self.work.cleanup)
        self.root = Path(self.work.name)
        self.product = self.root / "product.json"
        self.out = self.root / "out"
        self.spec = {"schema": 1, "kind": "product", "id": "robot-test", "version": "1.0.0",
                     "images": [dict(id=k, node=k, image="app", board="linux-x86-64", revision="contract-v1",
                                     target="host", profile="host", project="@xplat/examples/composition/project.json",
                                     depends_on=[] if k == "sensor" else ["sensor"]) for k in ("console", "sensor")]}

    def write(self):
        self.product.write_text(json.dumps(self.spec))
        return self.product

    def act(self, command, **options):
        return action(command, self.product, ROOT, self.out, **options)

    def test_plan_detects_cycle_duplicate_identity_and_path_escape(self):
        self.write()
        self.assertEqual([i["id"] for i in load_product(self.product, ROOT)[1]], ["sensor", "console"])
        for field, value, diagnostic in (("depends_on", ["console"], "cycle"), ("node", "console", "duplicate"),
                                         ("project", "../../unknown.json", "escapes")):
            item = self.spec["images"][1]
            original = item[field]
            item[field] = value
            with self.assertRaisesRegex(ValueError, diagnostic):
                load_product(self.write(), ROOT)
            item[field] = original

    def test_external_product_round_trip_and_atomic_failure(self):
        self.write()
        self.act("configure")
        self.act("build", locked=True)
        self.act("test", locked=True)
        archive = self.act("package", locked=True)
        self.act("verify", archive=archive)
        with zipfile.ZipFile(archive) as verified:
            proof = json.loads(verified.read("inventory.json"))["verification"]
            self.assertEqual({k: v["level"] for k, v in proof.items()}, {"console": "host", "sensor": "host"})
        before = archive.read_bytes()
        detached = self.root / "no-build"
        action("verify", self.product, ROOT, detached, archive=archive, expected_sha256=hashlib.sha256(before).hexdigest())
        with zipfile.ZipFile(archive) as built:
            embedded = self.root / "offline-product.json"
            embedded.write_bytes(built.read("product.json"))
        action("verify", embedded, ROOT, detached, archive=archive, expected_sha256=hashlib.sha256(before).hexdigest())
        self.assertFalse(detached.exists())
        with self.assertRaisesRegex(ValueError, "digest"):
            action("verify", self.product, ROOT, detached, archive=archive, expected_sha256="0"*64)
        self.assertEqual(before, self.act("package", locked=True).read_bytes())
        damaged = self.root / "damaged.zip"
        with zipfile.ZipFile(archive) as src, zipfile.ZipFile(damaged, "w") as dest:
            for name in src.namelist():
                data = src.read(name)
                dest.writestr(name, data+b"!" if name.endswith("app.elf") else data)
        with self.assertRaisesRegex(ValueError, "digest|inventory"):
            self.act("verify", archive=damaged)
        self.spec["images"][0]["board"] = "wrong-board"
        self.write()
        with self.assertRaisesRegex(ValueError, "lock"):
            self.act("package", locked=True)
        with self.assertRaisesRegex(ValueError, "board"):
            self.act("configure")
        self.assertEqual(before, archive.read_bytes())

    def test_packaging_requires_latest_success_and_keeps_previous_release_verifiable(self):
        project = self.root / "consumer"
        shutil.copytree(ROOT / "examples/composition", project)
        for row in self.spec["images"]:
            row["project"] = "consumer/project.json"
        self.write()
        flag = self.root / "fail"
        source = project / "app/main.c"
        source.write_text('#include <stdio.h>\nint main(void) { return fopen("' + flag.as_posix() +
                          '", "r") ? 7 : 0; }\n')
        self.act("configure")
        with self.assertRaisesRegex(ValueError, "successful.*test"):
            self.act("package", locked=True)
        self.act("test", locked=True)
        archive = self.act("package", locked=True)
        old = archive.read_bytes()
        flag.touch()
        with self.assertRaises((ValueError, subprocess.CalledProcessError)):
            self.act("test", locked=True)
        with self.assertRaisesRegex(ValueError, "successful.*test"):
            self.act("package", locked=True)
        self.assertEqual(archive.read_bytes(), old)
        self.act("verify", archive=archive)
        source.write_text('int main(void) { return 7; }\n')
        self.act("configure")
        with self.assertRaises((ValueError, subprocess.CalledProcessError)):
            self.act("test", locked=True)
        with self.assertRaisesRegex(ValueError, "successful.*test"):
            self.act("package", locked=True)
        self.assertEqual(archive.read_bytes(), old)
        self.act("verify", archive=archive)
        for options in (["--out-dir", str(self.out)], ["--sha256", hashlib.sha256(old).hexdigest()]):
            cli = subprocess.run([sys.executable, "-m", "xplat_engine", "verify", "--product", str(self.product),
                                  "--archive", str(archive), *options], cwd=ROOT, capture_output=True, text=True)
            self.assertEqual(cli.returncode, 0, cli.stderr)
