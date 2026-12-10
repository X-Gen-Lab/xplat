"""An external product consumes frozen target builds and verifies the published package."""
import hashlib
import json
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
