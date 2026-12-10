"""GNU BFD sections, Harvard address encodings and post-link physical bounds."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from xplat_engine.backends import gnu
from xplat_engine.common import build_env

ROOT = Path(__file__).resolve().parents[1]


def plan(memory, offsets=None):
    config = {} if offsets is None else {"bfd_offsets": offsets}
    return {"build": {"config": config}, "hardware": {"memory": memory}}


def region(space, origin, size, usage="sram"):
    return {"space": space, "origin": origin, "size": size, "usage": usage}


class PhysicalAddresses(unittest.TestCase):
    def test_second_physical_ram_bank_is_in_the_linked_budget(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            (work / "main.c").write_text(
                'volatile unsigned char samples[4096] __attribute__((section(".second")));\n'
                'void _start(void) { samples[0] = 1; for (;;) {} }\n')
            (work / "memory.ld").write_text(
                "MEMORY {\n FLASH (rx) : ORIGIN = 0x400000, LENGTH = 64K\n"
                " RAM (rw) : ORIGIN = 0x600000, LENGTH = 64K\n RAM2 (rw) : ORIGIN = 0x700000, LENGTH = 64K\n}\n"
                "SECTIONS { .text : { *(.text*) } >FLASH\n .second (NOLOAD) : { *(.second) } >RAM2 }\n")
            subprocess.run(["gcc", "-no-pie", "-nostdlib", "-Tmemory.ld", "main.c",
                            "-Wl,-Map,link.map", "-o", "app.elf"], cwd=work, check=True)
            layout = plan({"code": region("unified", 0x400000, 65536, "flash"),
                           "one": region("unified", 0x600000, 65536),
                           "two": region("unified", 0x700000, 65536)})
            config = layout["build"]["config"]
            config["memory_regions"] = {"flash": ["FLASH"], "ram": ["RAM"]}
            args = layout, work, {"objdump": "objdump"}, build_env()
            with self.assertRaisesRegex(ValueError, r".second VMA has no covering accounting region"):
                gnu.inspect(*args)
            config["memory_regions"]["ram"].append("RAM2")
            self.assertEqual(gnu.inspect(*args)["static_ram_bytes"], 4096)
            # With no linker role overrides the physical bank descriptors supply the roles.
            config["memory_regions"] = {}
            self.assertEqual(gnu.inspect(*args)["static_ram_bytes"], 4096)

    def test_harvard_addresses_and_contiguous_banks(self):
        memory = {"flash": region("code", 0, 128, "flash"), "a": region("data", 0, 16),
                  "b": region("data", 16, 16), "c": region("data", 64, 16)}
        layout = gnu.physical_ranges(plan(memory, {"code": 0, "data": 0x800000}))
        self.assertEqual(layout, [(0, 128), (0x800000, 0x800020), (0x800040, 0x800050)])
        gnu.check_physical(layout, ".data", "VMA", 0x800010, 16)
        with self.assertRaisesRegex(ValueError, r".data.*VMA.*physical memory"):
            gnu.check_physical(layout, ".data", "VMA", 0x80001f, 2)

    def test_encoded_spaces_are_unambiguous_and_complete(self):
        memory = {"a": region("code", 0, 32, "flash"), "b": region("data", 0, 16)}
        for offsets in [None, {}, {"code": 0}, {"code": 0, "data": False}, {"code": 0, "data": 16},
                        {"code": 0, "data": -17}, {"code": 0, "data": 2**64}, []]:
            with self.subTest(offsets=offsets), self.assertRaisesRegex(ValueError, "BFD"):
                gnu.physical_ranges(plan(memory, offsets))
        self.assertEqual(gnu.physical_ranges(plan({})), [])
        self.assertEqual(gnu.physical_ranges(plan({"flash": region("unified", 0x8000, 512, "flash")})),
                         [(0x8000, 0x8200)])
        self.assertEqual(gnu.physical_ranges(plan({"flash": region("code", 0x8000, 512, "flash")},
                                                  {"code": -0x8000})), [(0, 512)])

    @unittest.skipUnless(shutil.which("arm-none-eabi-gcc") and shutil.which("arm-none-eabi-objdump"),
                         "GNU Arm cross-compiler required")
    def test_consumer_part_too_small_and_wrong_load_address(self):
        def read(path):
            return json.loads(path.read_bytes())

        with tempfile.TemporaryDirectory() as folder:
            product = Path(folder) / "outside"
            shutil.copytree(ROOT / "examples/hardware/dual-uart", product)
            app = product / "app/main.c"
            app.write_text(app.read_text().replace(
                "int main(void) {", "static volatile unsigned int marker = 1U;\n"
                                   "int main(void) {\n    if (marker == 0U) { return 2; }"))
            project = product / "project.json"
            spec = read(project)
            spec["hardware"]["board"] = "board.json"
            project.write_text(json.dumps(spec))
            board = read(ROOT / "hardware/boards/nucleo-g474re/contract-v1.json")
            board["part"] = "part.json"
            (product / "board.json").write_text(json.dumps(board))
            part = read(ROOT / "hardware/parts/stm32g474ret6.json")
            part["soc"] = "@xplat/hardware/socs/stm32g474.json"

            def cli(*args):
                return subprocess.run([sys.executable, ROOT / "xplat.py", *args], cwd=product,
                                      capture_output=True, text=True)

            # The first link determines the actual .data load offset from the ELF.
            loader_limit = {}
            for change, error in [({}, None), ({"size": 800}, "VMA"),
                                  ({"origin": 0x09000000}, "VMA"), (loader_limit, "LMA")]:
                physical = dict(part, memory=dict(part["memory"], flash=dict(part["memory"]["flash"], **change)))
                (product / "part.json").write_text(json.dumps(physical))
                ready = cli("configure")
                self.assertEqual(ready.returncode, 0, ready.stderr)
                built = cli("build", "--locked")
                current = product / "build/g474-bare/current"
                if error is None:
                    self.assertEqual(built.returncode, 0, built.stderr)
                    image = (current / "app.elf").read_bytes()
                    report = read(current / "resources.json")
                    self.assertGreater(report["flash_bytes"], 800)
                    data = next(s for s in report["sections"] if s["name"] == ".data")
                    self.assertNotEqual(data["lma"], data["vma"])
                    loader_limit["size"] = data["lma"] + data["size"] - part["memory"]["flash"]["origin"] - 1
                else:
                    self.assertNotEqual(built.returncode, 0, built.stdout)
                    self.assertRegex(built.stderr, rf"ELF section .* {error} .* outside physical memory")
                    if current.exists():
                        self.assertEqual((current / "app.elf").read_bytes(), image)
