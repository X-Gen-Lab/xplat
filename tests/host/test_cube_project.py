"""Exercise the Cube ownership contract independently of the optional GNU/SDK replay."""
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

from xplat_engine.build.components import export_cube, verify_export
from xplat_engine.cli import dispatch
from xplat_engine.model.sdk_manifest import read_catalog
from xplat_engine.resolver import resolve


ROOT = Path(__file__).resolve().parents[2]
SAMPLE = ROOT / "examples/native/cube-project"
SDK = "stm32cube-g4@1.6.3"


class CubeProjectTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name)
        self.project = self.work / "consumer/project.json"
        shutil.copytree(SAMPLE, self.project.parent)
        self.data = json.loads(self.project.read_bytes())
        self.output = self.work / "export"
        self.sdk = self.work / "sdk"
        for name in self.data["cube"]["sdk_sources"]:
            path = self.sdk / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.touch()
        self.identity = dict(name=SDK, release=read_catalog(ROOT)[SDK], sha256="a" * 64)
        acquire = patch("xplat_engine.resolver.cube.source_sdk", return_value=(self.sdk, self.identity))
        acquire.start()
        self.addCleanup(acquire.stop)

    def resolve(self):
        self.project.write_text(json.dumps(self.data))
        return resolve(self.project, ROOT)

    def test_public_export_reuses_project_resolution_and_copies_only_portable_modules(self):
        with redirect_stdout(StringIO()):
            for action in ("export", "verify"):
                self.assertEqual(dispatch(["component", action, "--project", str(self.project),
                                           "--out-dir", str(self.output)], ROOT), 0)
        contract = json.loads((self.output / "xplat-components.json").read_bytes())
        self.assertEqual(contract["abi"]["part_id"], "stm32g474ret6")
        self.assertEqual(contract["sdk"], self.identity["sha256"])
        self.assertEqual(set(contract["components"]), {"contract.core", "contract.io", "foundation.crc16", "link.codec"})
        self.assertEqual(contract["resources"]["irq.SYSTICK"]["owner"], "target.g474-cube-project")
        self.assertFalse(list(self.output.rglob("main.c")))
        self.assertFalse(list(self.output.rglob("*.ld")))
        self.assertFalse(list(self.output.rglob("startup*")))
        self.assertIn("STATIC", (self.output / "CMakeLists.txt").read_text())
        self.assertNotIn(str(self.work), (self.output / "CMakeLists.txt").read_text())

    def test_changed_source_extra_export_and_registration_drift_are_rejected(self):
        plan, paths = self.resolve()
        export_cube(plan, paths, self.project, ROOT, self.output)
        with self.assertRaisesRegex(ValueError, "choose a new destination"):
            export_cube(plan, paths, self.project, ROOT, self.output)
        extra = self.output / "tree/extra.h"
        extra.touch()
        with self.assertRaisesRegex(ValueError, "does not match"):
            verify_export(plan, self.output)
        extra.unlink()
        self.identity["sha256"] = "b" * 64
        with self.assertRaisesRegex(ValueError, "does not match"):
            verify_export(self.resolve()[0], self.output)
        self.identity["sha256"] = "a" * 64
        (self.project.parent / "main.c").write_text("int main(void) {return 0;}\n")
        with self.assertRaisesRegex(ValueError, "does not match"):
            verify_export(self.resolve()[0], self.output)

    def test_second_owner_or_unrelated_runtime_cannot_claim_resources(self):
        for resource in ("gpio.PA5", "irq.SYSTICK", "irq.PENDSV"):
            self.data["hardware"] = {"claims": [{"owner": "other", "resource": resource}]}
            with self.assertRaisesRegex(ValueError, "conflicts|Cube owns"):
                self.resolve()
        del self.data["hardware"]
        self.data["tests"] = {self.data["target"]: {"executor": "zephyr-native"}}
        with self.assertRaisesRegex(ValueError, "runtime"):
            self.resolve()

    def test_missing_or_wrong_native_inputs_fail_before_export(self):
        spec = self.data["cube"]
        spec["files"].remove("app.ld")
        with self.assertRaisesRegex(ValueError, "linker script"):
            self.resolve()
        spec["files"].append("app.ld")
        spec["files"].append("./main.c")
        with self.assertRaisesRegex(ValueError, "aliased"):
            self.resolve()
        spec["files"].pop()
        spec["sdk_sources"][0] = spec["sdk_sources"][0].replace("g474", "g471")
        with self.assertRaisesRegex(ValueError, "startup"):
            self.resolve()

    def test_cube_initialization_template_copies_production_inputs(self):
        consumer = self.work / "external"
        with redirect_stdout(StringIO()):
            self.assertEqual(dispatch(["init", str(consumer), "--template", "cube-project"]), 0)
        for name in self.data["cube"]["files"]:
            self.assertEqual((consumer / name).read_bytes(), (SAMPLE / name).read_bytes())
        plan, _ = resolve(consumer / "project.json", ROOT)
        self.assertEqual(plan["owner"], "native-owned")
        self.assertEqual(plan["generated"], {})
