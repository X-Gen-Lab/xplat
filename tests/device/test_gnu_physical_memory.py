"""GNU BFD sections, Harvard address encodings and post-link physical bounds."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from xplat_engine.backends import gnu
from xplat_engine.model.build import check_budget
from xplat_engine.infrastructure.toolchain import build_env

ROOT = Path(__file__).resolve().parents[2]


def plan(memory, offsets=None):
    config = {} if offsets is None else {"bfd_offsets": offsets}
    return {"build": {"config": config}, "hardware": {"memory": memory}}


def region(space, origin, size, usage="sram"):
    return {"space": space, "origin": origin, "size": size, "usage": usage}


class PhysicalAddresses(unittest.TestCase):
    def test_unmapped_elf_cannot_supply_a_freestanding_ram_budget(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            (work / "main.c").write_text("volatile char input[64]; int main(void) { return input[0]; }")
            subprocess.run(["gcc", "main.c", "-o", "app.elf"], cwd=work, check=True)
            layout = plan({})
            layout.update(target="external", domain="bare", budget={"static_ram_bytes": 1024})
            layout["build"]["config"]["memory_regions"] = {}
            args = layout, work, {"objdump": "objdump"}, build_env()

            resources = gnu.inspect(*args)
            self.assertIn("unresolved", resources["physical_bank_accounting"])
            bss = next(row for row in resources["sections"] if row["name"] == ".bss")
            self.assertGreaterEqual(bss["size"], 64)
            self.assertFalse(bss["placements"])
            with self.assertRaisesRegex(ValueError, "cannot measure required budget static_ram_bytes"):
                check_budget(layout, resources)

            layout["domain"] = "posix"
            resources = gnu.inspect(*args)
            self.assertGreaterEqual(resources["static_ram_bytes"], 64)
            check_budget(layout, resources)

    @unittest.skipUnless(shutil.which("arm-none-eabi-gcc") and shutil.which("arm-none-eabi-objdump"),
                         "GNU Arm cross-compiler required")
    def test_g474_sram2_and_ccm_primary_and_alias_charge_physical_banks(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            (work / "main.c").write_text(
                '__attribute__((section(".second"))) char second[4096];\n'
                '__attribute__((section(".fast"))) char fast[96];\n'
                '__attribute__((section(".mirror"))) char mirror[96];\n'
                'int main(void) { return 0; }\n')
            (work / "component.json").write_text(json.dumps({
                "schema": 2, "kind": "component", "id": "memory.consumer", "version": "1.0.0",
                "sources": ["main.c"], "headers": [], "dependencies": [],
                "requires": {}, "provides": {}, "uses": [],
            }))
            target = json.loads((ROOT / "platform/targets/g474-bare.json").read_text())
            target.update(id="memory-g474", sources=["@xplat/platform/providers/bsp/stm32g474/src/startup.c"], files={"linker": "memory.ld"})
            target["config"]["memory_regions"]["ram"].extend(["SRAM2", "CCM", "CCM_ALIAS"])
            (work / "target.json").write_text(json.dumps(target))
            project = {"schema": 2, "name": "memory-g474", "target": "memory-g474", "profile": "standard",
                       "application": "memory.consumer", "manifests": ["component.json"],
                       "target_manifests": ["target.json"], "providers": {}}
            script = (ROOT / "platform/providers/bsp/stm32g474/linker/g474.ld").read_text().replace(
                "    RAM (rwx)", "    SRAM2 (rw) : ORIGIN = 0x20014000, LENGTH = 16K\n"
                "    CCM (rw) : ORIGIN = 0x10000000, LENGTH = 32K\n"
                "    CCM_ALIAS (rw) : ORIGIN = 0x20018000, LENGTH = 32K\n    RAM (rwx)")

            def build(sections, budget):
                (work / "project.json").write_text(json.dumps(dict(project, budget=budget)))
                (work / "memory.ld").write_text(script.replace("    ASSERT", sections + "\n    ASSERT"))
                cli = [sys.executable, ROOT / "xplat.py"]
                subprocess.run([*cli, "configure"], cwd=work, capture_output=True, check=True)
                return subprocess.run([*cli, "build", "--locked"], cwd=work, capture_output=True, text=True)

            fast = "    .fast (NOLOAD) : { KEEP(*(.fast)) } >CCM"
            mirror = "    .mirror (NOLOAD) : { KEEP(*(.mirror)) } >CCM_ALIAS"
            second = "    .second (NOLOAD) : { KEEP(*(.second)) } >SRAM2"
            limited = build(fast, {"static_ram_bytes": 0})
            self.assertNotEqual(limited.returncode, 0)
            # The two startup words (application state and result) also consume SRAM1.
            self.assertIn("measured 104 bytes exceeds budget 0", limited.stderr)

            original = build(second + "\n" + mirror, {"static_ram_bytes": 4192})
            self.assertNotEqual(original.returncode, 0)
            self.assertIn("measured 4200 bytes exceeds budget 4192", original.stderr)
            linked = build(second + "\n" + mirror, {"static_ram_bytes": 4200})
            self.assertEqual(linked.returncode, 0, linked.stderr)
            current = work / "build/memory-g474/current"
            saved = current.resolve()
            report = json.loads((current / "resources.json").read_bytes())
            self.assertEqual(report["static_ram_bytes"], 4200)
            self.assertEqual(next(row for row in report["sections"] if row["name"] == ".bss")["size"], 8)
            sections = {row["name"]: row for row in report["sections"]}
            self.assertEqual(sections[".second"]["placements"], [
                dict(kind="VMA", address=0x20014000, size=4096, space="unified",
                     window="sram2", bank="sram2", offset=0, role="ram")])
            self.assertEqual(sections[".mirror"]["placements"], [
                dict(kind="VMA", address=0x20018000, size=96, space="unified",
                     window="ccm-bus-alias", bank="ccm", offset=0, role="ram")])

            double = build(fast + "\n" + mirror, {})
            self.assertNotEqual(double.returncode, 0)
            self.assertIn("overlap in physical bank ccm", double.stderr)
            self.assertEqual(current.resolve(), saved)

    def test_numeric_ram_budget_requires_a_matching_physical_bank(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            (work / "main.c").write_text("void _start(void) {}\n")
            (work / "memory.ld").write_text(
                "MEMORY {\n FLASH (rx) : ORIGIN = 0x400000, LENGTH = 64K\n"
                " RAM (rw) : ORIGIN = 0x600000, LENGTH = 64K\n}\n"
                "SECTIONS { .text : { *(.text*) } > FLASH }\n")
            subprocess.run(["gcc", "-no-pie", "-nostdlib", "-Tmemory.ld", "main.c",
                            "-Wl,--build-id=none,-Map,link.map", "-o", "app.elf"], cwd=work, check=True)
            banks = {"code": region("unified", 0x400000, 65536, "flash")}
            layout = plan(banks)
            layout.update(target="external", domain="bare", budget={"static_ram_bytes": 0})
            layout["build"]["config"]["memory_regions"] = {"flash": ["FLASH"], "ram": ["RAM"]}
            for data in (None, region("unified", 0x700000, 65536), region("unified", 0x600000, 65536, "other")):
                with self.subTest(data=data):
                    if data is not None:
                        banks["data"] = data
                    resources = gnu.inspect(layout, work, {"objdump": "objdump"}, build_env())
                    self.assertIn("no authoritative ram window", resources["physical_bank_accounting"])
                    self.assertNotIn("static_ram_bytes", resources)
                    with self.assertRaisesRegex(ValueError, "cannot measure required budget static_ram_bytes"):
                        check_budget(layout, resources)
            banks["data"] = region("unified", 0x600000, 65536)
            resources = gnu.inspect(layout, work, {"objdump": "objdump"}, build_env())
            self.assertNotIn("physical_bank_accounting", resources)
            self.assertEqual(resources["static_ram_bytes"], 0)
            check_budget(layout, resources)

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

    def test_physical_aliases_padding_and_reserved_storage(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            # Explicit read-only NOBITS avoids ld 2.38's writable synthetic output section.
            source = ('__asm__(".pushsection .future,\\"a\\",@nobits\\n.space 16\\n.popsection");\n'
                      "volatile unsigned data = 7; volatile unsigned char scratch[13];\nvoid _start(void) {}\n")
            (work / "main.c").write_text(source)
            script = """MEMORY {
              FLASH (rx) : ORIGIN = 0x100000, LENGTH = 16K
              DTCM (rw) : ORIGIN = 0x200000, LENGTH = 4K
              FAST (rw) : ORIGIN = 0x300000, LENGTH = 4K
              ALTERNATE (rw) : ORIGIN = 0x300000, LENGTH = 4K
              MIRROR (rw) : ORIGIN = 0x400000, LENGTH = 4K
            }
            SECTIONS {
              /DISCARD/ : { *(.note*) }
              .text : { *(.text*) } >FLASH
              .data : { *(.data*) } >DTCM AT>FLASH
              .bss : { *(.bss*) } >DTCM
              .future 0x100400 : { *(.future) } >FLASH
              .arena 0x300020 (NOLOAD) : { . += 32; } >FAST
              .extension 0x400080 (NOLOAD) : { . += 8; } >MIRROR
            }"""
            banks = {"rom": region("unified", 0x100000, 16384, "flash"),
                     "dtcm": region("unified", 0x200000, 4096),
                     "ccm": region("unified", 0x300000, 4096),
                     "mirror": dict(region("unified", 0x400000, 4096), alias_of="ccm")}
            layout = plan(banks)
            groups = {"flash": ["FLASH"], "ram": ["DTCM", "FAST", "ALTERNATE", "MIRROR"]}
            layout["build"]["config"]["memory_regions"] = groups

            def measure(linker):
                (work / "memory.ld").write_text(linker)
                subprocess.run(["gcc", "-fno-asynchronous-unwind-tables", "-nostdlib", "-no-pie",
                                "-Wl,--build-id=none,-Map,link.map,-T,memory.ld", "main.c", "-o", "app.elf"],
                               cwd=work, check=True)
                return gnu.inspect(layout, work, {"objdump": "objdump"}, build_env())

            measured = measure(script)
            by_name = {r["name"]: r for r in measured["sections"]}
            charges = {r["bank"]: r for r in measured["bank_charges"]}
            self.assertEqual([r["role"] for r in by_name[".data"]["placements"]], ["ram", "flash"])
            self.assertEqual(by_name[".future"]["category"], "zero-fill-or-reservation")
            self.assertEqual(by_name[".future"]["file_payload_bytes"], 0)
            self.assertEqual(measured["flash_bytes"], 0x410)
            self.assertLess(measured["load_bytes"], 0x400)
            self.assertEqual(charges["ccm"]["allocated_bytes"], 40)
            self.assertEqual(charges["ccm"]["charged_bytes"], 136)
            self.assertEqual(charges["ccm"]["padding_bytes"], 96)
            self.assertEqual(measured["static_ram_bytes"], 136 + charges["dtcm"]["charged_bytes"])
            self.assertIsNone(measured["stack_peak_bytes"])
            with self.assertRaisesRegex(ValueError, r"\.bss has a writable VMA in read-only physical flash"):
                measure(script.replace(".bss : { *(.bss*) } >DTCM", ".bss : { *(.bss*) } >FLASH"))
            with self.assertRaisesRegex(ValueError, r"overlap in physical bank ccm"):
                measure(script.replace("0x400080", "0x400030"))
            with self.assertRaisesRegex(ValueError, "overlapping linker accounting regions"):
                measure(script.replace("ORIGIN = 0x300000, LENGTH = 4K\n              MIRROR",
                                       "ORIGIN = 0x300010, LENGTH = 4K\n              MIRROR"))

            # One initialized byte can use different bus windows for the same backing cell.
            copied = script.replace(".bss :", ".copied 0x300100 : AT(0x400100) { BYTE(11) } >FAST\n .bss :")
            usage = measure(copied)
            row = next(s for s in usage["sections"] if s["name"] == ".copied")
            self.assertEqual([p["offset"] for p in row["placements"]], [256, 256])
            ccm = next(b for b in usage["bank_charges"] if b["bank"] == "ccm")
            self.assertEqual(ccm["allocated_bytes"], 41)
            # A single section that wraps around to its own physical bytes is invalid.
            banks["mirror"]["origin"] = 0x301000
            layout["build"]["config"]["memory_regions"] = {}
            wrapped = script.replace("0x400000, LENGTH = 4K", "0x300000, LENGTH = 8K")
            wrapped = wrapped.replace(".arena 0x300020 (NOLOAD) : { . += 32; } >FAST",
                                      ".arena 0x300000 (NOLOAD) : { . += 8192; } >MIRROR")
            wrapped = wrapped.replace(".extension 0x400080 (NOLOAD) : { . += 8; } >MIRROR", "")
            with self.assertRaisesRegex(ValueError, "overlap in physical bank ccm"):
                measure(wrapped)

    def test_alias_metadata_requires_an_equal_primary_bank(self):
        from xplat_engine.catalog.hardware import memory_map

        banks = {"a": region("u", 0, 64), "b": dict(region("u", 128, 64), alias_of="a")}

        def validate():
            return memory_map({"memory": banks}, {}, {"address_spaces": ["u"]}, "fixture")
        self.assertEqual(validate()["b"]["alias_of"], "a")
        for bad in ({"alias_of": "missing"}, {"alias_of": "b"}, {"size": 32}, {"usage": "flash"}):
            original = banks["b"]
            banks["b"] = dict(original, **bad)
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, "alias"):
                validate()
            banks["b"] = original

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
            board = read(ROOT / "platform/hardware/boards/nucleo-g474re/contract-v1.json")
            board["part"] = "part.json"
            (product / "board.json").write_text(json.dumps(board))
            part = read(ROOT / "platform/hardware/parts/stm32g474ret6.json")
            part["soc"] = "@xplat/platform/hardware/socs/stm32g474.json"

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
                current = product / "build/g474-bare/current"
                if error is None:
                    self.assertEqual(ready.returncode, 0, ready.stderr)
                    built = cli("build", "--locked")
                    self.assertEqual(built.returncode, 0, built.stderr)
                    image = (current / "app.elf").read_bytes()
                    report = read(current / "resources.json")
                    self.assertGreater(report["flash_bytes"], 800)
                    data = next(s for s in report["sections"] if s["name"] == ".data")
                    self.assertNotEqual(data["lma"], data["vma"])
                    loader_limit["size"] = data["lma"] + data["size"] - part["memory"]["flash"]["origin"] - 1
                else:
                    self.assertNotEqual(ready.returncode, 0, ready.stdout)
                    self.assertIn("reviewed package", ready.stderr)
                    self.assertEqual((current / "app.elf").read_bytes(), image)
                    # Test post-link enforcement independently of the earlier catalog check.
                    resolved = read(current / "build-ir.json")
                    resolved["hardware"]["memory"]["flash"].update(change)
                    with self.assertRaisesRegex(ValueError, rf"ELF section .* {error} .* outside physical memory"):
                        gnu.inspect(resolved, current, {"objdump": "arm-none-eabi-objdump"}, build_env())
