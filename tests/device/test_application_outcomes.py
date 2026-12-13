"""A matching peripheral trace cannot override a failed main on existing targets."""
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]


class ApplicationOutcomeTests(unittest.TestCase):
    def exercise(self, example):
        with tempfile.TemporaryDirectory(prefix="xplat-outcome-") as directory:
            home, out = Path(directory) / "consumer", Path(directory) / "out"
            shutil.copytree(ROOT / "examples" / example, home)
            if example == "riscv":
                shutil.copytree(ROOT / "examples/composition/app", home / "app")
                plan = home / "project.json"
                plan.write_text(plan.read_text().replace("@xplat/examples/composition/app/", "app/"))
            source = home / "app/main.c"
            original = source.read_text()
            last = original.rindex("    return ")
            for code in (0, 23, 0):
                source.write_text(original if not code else original[:last] + "    return 23;\n}\n")
                for verb in (["configure"], ["test", "--locked"], ["verify", "--require-test"], ["package", "--locked"]):
                    result = subprocess.run([sys.executable, ROOT / "xplat.py", *verb, "--project", "project.json",
                                             "--out-dir", out], cwd=home, text=True, capture_output=True, timeout=180)
                    failed = bool(code and verb[0] != "configure")
                    self.assertEqual(result.returncode, int(failed), (example, code, verb, result.stderr, result.stdout))
                    if failed:
                        reason = "unsuccessful application exit: 23" if verb[0] == "test" else "no successful current test"
                        self.assertIn(reason, result.stderr)

    def test_rv32_exit_and_recovery(self):
        self.exercise("riscv")

    def test_dual_uart_exit_and_recovery(self):
        self.exercise("hardware/dual-uart")

    def test_avr_exit_and_recovery(self):
        self.exercise("hardware/pin-output")
