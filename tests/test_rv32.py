"""Exercise the optional RV32 target, including a failing observation of an actual ELF."""
import json
import re
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class Rv32Hardware(unittest.TestCase):
    def test_cpu_memory_model_is_locked_and_agrees_with_link_windows(self):
        from xplat_engine.resolver import resolve

        plan, _ = resolve(ROOT / "examples/riscv/project.json", ROOT)
        hardware = plan["hardware"]
        self.assertEqual([hardware[key]["id"] for key in ("architecture", "core", "soc", "part", "board")],
                         ["rv32imac", "qingke-v4b", "ch32v203", "ch32v203c8t6", "ch32v203c8t6-flash-ref"])
        self.assertEqual(plan["abi"]["address_spaces"], ["unified"])
        self.assertEqual(plan["abi"]["architecture_id"], "rv32imac")
        self.assertEqual(plan["abi"]["compiler_abi"], "ilp32")
        self.assertEqual(plan["initialization"], [])
        hierarchy = {"architectures", "cores", "socs", "parts", "boards"}
        parents = [Path(key).parts[2] for key in plan["inputs"] if key.startswith("platform/hardware/")
                   and Path(key).parts[2] in hierarchy]
        self.assertCountEqual(parents, hierarchy)
        regions = hardware["memory"]
        model = (ROOT / "providers/hardware/ch32v203/cpu-memory.repl").read_text()
        script = (ROOT / "providers/hardware/ch32v203/ch32v203.ld").read_text()
        for name, origin, length in (("flash", 0, 65536), ("sram", 0x20000000, 20480)):
            self.assertEqual((regions[name]["space"], regions[name]["origin"], regions[name]["size"]),
                             ("unified", origin, length))
            match = re.search(rf"{name}: .* @ sysbus (0x[0-9A-Fa-f]+)\s+size: (0x[0-9A-Fa-f]+)", model)
            self.assertIsNotNone(match, name)
            self.assertEqual(tuple(int(value, 16) for value in match.groups()), (origin, length))
            section = "FLASH" if name == "flash" else "RAM"
            match = re.search(rf"{section} \(.*?\)\s*:\s*ORIGIN = (0x[0-9A-Fa-f]+), LENGTH = (\d+)K", script)
            self.assertIsNotNone(match, section)
            self.assertEqual((int(match[1], 16), int(match[2]) * 1024), (origin, length))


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
