"""Guard PR dependency coverage and rejection of incomplete matrix receipts."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from engineering.ci.impact import ROOT, TARGETS, changed_paths, select
from engineering.ci.stm32_job import verify


class ImpactTests(unittest.TestCase):
    def test_implicit_port_archive_and_shared_hal_consumer(self):
        result = select(["platform/dependencies/cache/FreeRTOS-Kernel-V11.1.0.tar.gz"])
        rows = result["matrix"]["include"]
        self.assertFalse(result["full"])
        self.assertEqual(len(rows), 6)
        self.assertEqual(sum(r["qemu"] for r in rows), 1)
        self.assertIn("stm32-robot-controller", result["products"])
        self.assertTrue(all(n.endswith("-freertos") for row in rows for n in row["targets"]))
        result = select(["platform/providers/device/cube-serial/src/serial.c"])
        rows = result["matrix"]["include"]
        self.assertEqual(len(rows), 6)
        self.assertTrue(all("tests/device/serial/project.json" in r["devices"] for r in rows))

    def test_board_and_indirect_core_consumers(self):
        result = select(["platform/hardware/boards/stm32f407vg-ref/contract-v1.json"])
        self.assertFalse(result["full"], result["reasons"])
        self.assertEqual(result["targets"], ["f407-cube", "f407-cube-freertos"])
        self.assertEqual(result["sdks"], [TARGETS["f407-cube"]["source_sdk"]["id"]])
        self.assertEqual(len(result["matrix"]["include"]), 1)
        shared = select(["platform/hardware/cores/cortex-m4f.json"])
        self.assertIn("g474-zephyr", shared["targets"])
        self.assertIn("f407-cube-freertos", shared["targets"])
        self.assertNotIn("g071-cube", shared["targets"])
        self.assertIn("robot-lab", shared["products"])
        self.assertIn("esp-robot-gateway", shared["products"])
        self.assertIn("zephyr-stm32@4.2.0", shared["sdks"])
        self.assertIn("zephyr@4.2.0", shared["sdks"])

    def test_provider_headers_and_runtime_are_not_bare_firmware(self):
        result = select(["platform/providers/runtime/cortex-rtos/include/xp_cortex_config.h"])
        self.assertEqual(result["targets"], sorted(n for n, d in TARGETS.items() if d["domain"] == "freertos"))
        self.assertEqual(sum(r["qemu"] for r in result["matrix"]["include"]), 1)
        result = select(["examples/stm32/constructor.cpp"])
        self.assertEqual(result["targets"], sorted(TARGETS))
        result = select(["examples/8051/project.json"])
        self.assertIn("robot-lab", result["products"])
        self.assertIn("esp-robot-gateway", result["products"])

    def test_project_owned_files_reach_the_same_sdk_runner(self):
        result = select(["examples/native/cube-project/app.ld"])
        self.assertFalse(result["full"], result["reasons"])
        self.assertIn("g474-cube-project", result["targets"])
        self.assertIn("g474-cube", result["targets"])
        self.assertEqual(len(result["matrix"]["include"]), 1)
        self.assertIn("offset", result["matrix"]["include"][0]["cases"])

    def test_project_fixtures_and_peripheral_sources_are_inputs(self):
        result = select(["platform/providers/bsp/stm32g474/model/nucleo-g474re.repl"])
        self.assertTrue({"g474-cube", "g474-cube-freertos"} <= set(result["targets"]))
        self.assertIn("offset", result["matrix"]["include"][0]["models"])
        result = select(["tests/device/motor/project.json"])
        self.assertIn("tests/device/motor/project.json", result["matrix"]["include"][0]["devices"])
        self.assertIn("g474-cube", result["targets"])

    def test_legacy_g474_inputs_select_the_make_replay(self):
        for path in ("platform/providers/bsp/stm32g474/linker/g474.ld",
                     "platform/providers/bsp/stm32g474/src/startup.c",
                     "examples/hardware/g474-link/Makefile", "tests/device/runtime/Makefile"):
            with self.subTest(path=path):
                result = select([path])
                self.assertFalse(result["full"])
                self.assertIn("offset", result["matrix"]["include"][0]["cases"])

    def test_docs_cannot_mask_missing_inputs_or_unknown_paths(self):
        self.assertFalse(select(["README.md"])["matrix"]["include"])
        for path in ("missing/project.json", "host/src/xplat_engine/build/station.py",
                     "platform/dependencies/sdk/releases.json", ".github/workflows/ci.yml"):
            with self.subTest(path=path):
                report = select(["README.md", path])
                self.assertTrue(report["full"])
                self.assertEqual({name for group in report["matrix"]["include"] for name in group["targets"]},
                                 set(TARGETS))
        for base in ("", None, "0" * 40, "HEAD"):
            self.assertIsNone(changed_paths(base))
        self.assertTrue(select([])["full"])

    def test_actual_git_diff_and_job_outputs(self):
        base = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
        self.assertEqual(changed_paths(base), set())
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "plan"
            raw = subprocess.check_output([sys.executable, ROOT / "engineering/ci/impact.py",
                                           "--base", base, "--github-output", output], cwd=tmp)
            report = json.loads(raw)
            published = dict(line.split("=", 1) for line in output.read_text().splitlines())
        self.assertEqual(report["revision"], base)
        self.assertEqual(json.loads(published["matrix"]), report["matrix"])
        self.assertEqual(int(published["jobs"]), len(report["matrix"]["include"]))
        self.assertGreaterEqual(int(published["jobs"]), 6)

    def test_skip_stale_or_unobserved_cases_are_rejected(self):
        row = dict(sdk="sdk", models=["app"], cases={"app": "board"})
        model = dict(target="board", sdk="sdk", observation={"probe": 4}, level="MODEL_VERIFIED")
        current = dict(revision="rev", dirty=False, cases={"app": model})
        for invalid in (dict(revision="old"), dict(dirty=True), dict(cases={}),
                        dict(cases={"app": dict(model, level="BUILD_VERIFIED")}),
                        dict(cases={"app": dict(model, sdk="other")}), dict(cases={"app": dict(model, observation=None)})):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                verify(row, {**current, **invalid}, "rev")
