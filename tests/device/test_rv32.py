"""Exercise the optional RV32 target, including a failing observation of an actual ELF."""
import json
import os
import re
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]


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
        parents = [Path(key).parts[3] for key in plan["inputs"] if key.startswith("platform/platform/hardware/")
                   and Path(key).parts[3] in hierarchy]
        self.assertCountEqual(parents, hierarchy)
        regions = hardware["memory"]
        model = (ROOT / "platform/providers/bsp/ch32v203/model/cpu-memory.repl").read_text()
        script = (ROOT / "platform/providers/bsp/ch32v203/linker/ch32v203.ld").read_text()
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
        self.assertIn("STACK_RESERVE = 256;", script)
        self.assertIn("LENGTH = 20K - STACK_RESERVE", script)

    @unittest.skipUnless(shutil.which("riscv64-unknown-elf-gcc"), "GNU RV32 cross-compiler required")
    def test_linker_keeps_reserved_stack_outside_static_allocations(self):
        script = ROOT / "platform/providers/bsp/ch32v203/linker/ch32v203.ld"
        with tempfile.TemporaryDirectory() as temp:
            work = Path(temp)
            source = work / "main.c"
            command = ["riscv64-unknown-elf-gcc", "-march=rv32imac", "-mabi=ilp32", "-nostdlib",
                       "-T", script, source, "-o", work / "app.elf"]
            for size, expected in ((20480 - 256, True), (20480 - 256 + 4, False)):
                with self.subTest(static_bytes=size):
                    source.write_text(f"unsigned char storage[{size}]; void _start(void) {{}}\n")
                    result = subprocess.run(command, cwd=work, capture_output=True, text=True)
                    if expected:
                        self.assertEqual(result.returncode, 0, result.stderr)
                    else:
                        self.assertNotEqual(result.returncode, 0)
                        self.assertRegex(result.stderr, r"(?:not fit in region|region .* overflowed)")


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
            tools = root / "tools"
            tools.mkdir()
            runner = tools / "renode"
            installed = shlex.quote(shutil.which("renode"))
            runner.write_text("#!/bin/sh\n"
                              'if [ "$1" = --version ] && [ "${XPLAT_RV32_TEST_MARKER:-}" ]; then exit 23; fi\n'
                              f'exec {installed} "$@"\n')
            runner.chmod(0o700)
            env = dict(os.environ, PATH=str(tools) + os.pathsep + os.environ["PATH"], XPLAT_RV32_TEST_MARKER="1")
            subprocess.run([*cli, "configure", *args], check=True, capture_output=True, env=env)
            execution = subprocess.run([*cli, "simulate", *args, "--locked"], capture_output=True, text=True, env=env)
            self.assertEqual(execution.returncode, 0, execution.stderr)
            result = json.loads((out / "current/test-result.json").read_bytes())
            self.assertEqual(result["symbols"]["xplat_example_crc"], 0xe3b3)
            self.assertEqual(result["exit_code"], 0)
            resources = json.loads((out / "current/resources.json").read_bytes())
            self.assertEqual(resources["stack_reservation_bytes"], 256)
            self.assertIsNone(resources["stack_peak_bytes"])
            previous = (out / "current").resolve()
            spec["tests"]["ch32v203"]["probes"]["xplat_example_crc"][1] = 1
            project.write_text(json.dumps(spec))
            subprocess.run([*cli, "configure", *args], check=True, capture_output=True, env=env)
            invalid = subprocess.run([*cli, "simulate", *args, "--locked"], capture_output=True, text=True, env=env)
            self.assertNotEqual(invalid.returncode, 0)
            self.assertIn("observed", invalid.stderr)
            self.assertEqual((out / "current").resolve(), previous)
