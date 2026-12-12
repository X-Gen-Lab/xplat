"""Release checks for archived kernel inputs, policy refusals and threshold arithmetic."""
import json
from pathlib import Path
import unittest

from tests.host.test_engine_ir import ProductFixture
from engineering.release.release_coverage import measured
from xplat_engine.resolver import resolve

ROOT = Path(__file__).resolve().parents[2]


class ReleaseCoverageTests(ProductFixture):
    def test_freertos_sources_headers_and_vector_files_reach_the_ir(self):
        plan, _ = resolve(ROOT / "examples/communication/project.json", ROOT, target="g474-freertos", profile="standard")
        self.assertTrue(plan["archives"])
        self.assertTrue(any(p.startswith("archive/") and p.endswith("/tasks.c") for p in plan["sources"]))
        self.assertTrue(any(p.startswith("archive/") and p.endswith("/FreeRTOS.h") for p in plan["headers"]))
        self.assertTrue(set(plan["test"]["files"].values()) <= plan["inputs"].keys())

    def test_unknown_postlink_check_is_an_error(self):
        profile = self.sdk / "platform/profiles/host.json"
        data = json.loads(profile.read_bytes())
        data["checks"] = ["unknown_check"]
        profile.write_text(json.dumps(data))
        with self.assertRaisesRegex(ValueError, "unknown_check"):
            resolve(self.path, self.sdk)

    def test_gate_checks_each_exact_fraction_and_rejects_missing_counters(self):
        # Rounding to two decimals yields 90.00 for this failing fraction.
        name = "platform/components/link.session/src/link_work.c"
        row = measured(name, "lines", 18000, 20001, range(2001))
        self.assertEqual(row["percent"], 90.00)
        self.assertFalse(row["passed"])
        self.assertTrue(measured(name, "lines", 9, 10, [7])["passed"])
        with self.assertRaisesRegex(ValueError, "incomplete"):
            measured(name, "lines", 0, 0, [])
        with self.assertRaisesRegex(ValueError, "incomplete"):
            measured(name, "lines", 1, 3, [7])
