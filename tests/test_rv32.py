"""Exercise the optional RV32 target, including a failing observation of an actual ELF."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(shutil.which("riscv64-unknown-elf-gcc") and shutil.which("renode"),
                     "CH32 CPU/memory execution requires RV32 GCC and Renode")
class Rv32ModelTests(unittest.TestCase):
    def test_model_and_wrong_expected_value(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            project = root / "project.json"
            spec = json.loads((ROOT / "examples/riscv/project.json").read_text())
            project.write_text(json.dumps(spec))
            out = root / "out"
            cli = [sys.executable, ROOT / "xplat.py"]
            args = ["--project", project, "--out-dir", out]
            subprocess.run([*cli, "configure", *args], check=True, capture_output=True)
            subprocess.run([*cli, "simulate", *args, "--locked"], check=True, capture_output=True)
            result = json.loads((out / "current/test-result.json").read_bytes())
            self.assertEqual(result["symbols"]["xplat_example_crc"], 0xe3b3)
            previous = (out / "current").resolve()
            spec["tests"]["ch32v203"]["probes"]["xplat_example_crc"][1] = 1
            project.write_text(json.dumps(spec))
            subprocess.run([*cli, "configure", *args], check=True, capture_output=True)
            invalid = subprocess.run([*cli, "simulate", *args, "--locked"], capture_output=True, text=True)
            self.assertNotEqual(invalid.returncode, 0)
            self.assertIn("observed", invalid.stderr)
            self.assertEqual((out / "current").resolve(), previous)
