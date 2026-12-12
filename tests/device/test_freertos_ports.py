"""Archive identity, Cortex-M execution policy and incompatible ABI rejection."""
import json
from pathlib import Path
import unittest

from xplat_engine.model.archive_inputs import resolve_archives
from xplat_engine.model.freertos import cortex_kernel
from xplat_engine.model.manifest import Inputs, ProjectError

ROOT = Path(__file__).resolve().parents[2]


class FreeRTOSPorts(unittest.TestCase):
    def test_input_members_match_kernel_and_notices(self):
        notice = json.loads((ROOT / "licenses/source-archive-notices.json").read_bytes())
        legacy = json.loads((ROOT / "platform/targets/g474-freertos.json").read_bytes())["archives"][0]
        for cpu, fpu, revision, port in (
            ("cortex-m0plus", None, None, "ARM_CM0"),
            ("cortex-m3", None, None, "ARM_CM3"),
            ("cortex-m4", "fpv4-sp-d16", None, "ARM_CM4F"),
            ("cortex-m7", "fpv5-d16", "r0p0", "ARM_CM7/r0p1"),
            ("cortex-m7", "fpv5-d16", "r0p1", "ARM_CM7/r0p1"),
            ("cortex-m7", "fpv5-d16", "r1p1", "ARM_CM4F"),
            ("cortex-m33", "fpv5-sp-d16", None, "ARM_CM33_NTZ/non_secure"),
        ):
            with self.subTest(cpu=cpu, revision=revision):
                abi = ["-mthumb", "-mcpu=" + cpu]
                if fpu:
                    abi.extend(["-mfpu=" + fpu, "-mfloat-abi=hard"])
                kernel = cortex_kernel(cpu, abi, revision=revision)
                for field in ("file", "id", "sha256", "prefix"):
                    self.assertEqual(kernel[field], legacy[field])
                inputs = Inputs(ROOT, ROOT)
                result = resolve_archives([kernel], "platform", ROOT, inputs)
                selected = result["archives"][0]
                self.assertIn(f"portable/GCC/{port}/port.c", selected["members"])
                self.assertIn("timers.c", selected["members"])
                self.assertIn("queue.c", selected["members"])
                self.assertTrue(set(selected["members"]) <= set(notice[selected["sha256"]][0]["members"]))
                self.assertFalse(any("heap" in member for member in selected["members"]))

    def test_unsupported_execution_policies_and_abis(self):
        cpu = "cortex-m4"
        abi = ["-mthumb", "-mcpu=" + cpu, "-mfpu=fpv4-sp-d16", "-mfloat-abi=softfp"]
        self.assertIn("portable/GCC/ARM_CM4F/port.c", cortex_kernel(cpu, abi)["sources"])
        for options in ({"mpu": True}, {"trustzone": True}, {"revision": "r1p1"}, {"trustzone": 0}):
            with self.assertRaises(ProjectError):
                cortex_kernel(cpu, abi, **options)
        for wrong in (abi[1:], abi[:-1], abi[:-2] + ["-mfloat-abi=soft"],
                      abi + ["-mcpu=cortex-m7"], abi + ["-mfloat-abi=soft"],
                      abi + ["-mcmse"], abi + ["-march=armv6-m"], abi + ["-mthumb"]):
            with self.assertRaises(ProjectError):
                cortex_kernel(cpu, wrong)
        with self.assertRaisesRegex(ProjectError, "no FPU"):
            cortex_kernel("cortex-m3", ["-mcpu=cortex-m3", "-mthumb", "-mfpu=fpv4-sp-d16"])
        for revision in (None, "r9p9"):
            with self.assertRaisesRegex(ProjectError, "revision"):
                cortex_kernel("cortex-m7", ["-mcpu=cortex-m7", "-mthumb", "-mfpu=fpv5-d16",
                                            "-mfloat-abi=hard"], revision=revision)
