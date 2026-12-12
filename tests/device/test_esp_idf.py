"""Negative and cross-ISA checks for a frozen native plan."""
import json
from pathlib import Path
import tempfile
import unittest

from xplat_engine.backends.native import configuration_inputs, configured_units, native_env
from xplat_engine.backends.native.esp_idf import check_elf, target_toolchain, validate_isa


class EspIdfSelectionTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.build = self.root / "native-build"
        self.build.mkdir()

    def test_rom_symbols_use_sdk_directory_separator_contract(self):
        tools = {"sdk": self.root / "sdk", "idf_tools_path": self.root / "tools",
                 "python": self.root / "venv/bin/python", "rom_elfs": self.root / "roms"}
        env = native_env({"framework": "esp-idf", "board": "esp32c3"}, self.root, tools, {})
        name = "esp32c3_rev0_rom.elf"
        self.assertEqual(Path(env["ESP_ROM_ELF_DIR"] + name), tools["rom_elfs"] / name)

    def test_cmake_main_processor_wins_over_ulp_and_rejects_preview(self):
        tools = self.root / "tools"
        (tools / "idf_py_actions").mkdir(parents=True)
        (tools / "idf_py_actions/constants.py").write_text(
            "SUPPORTED_TARGETS = ['esp32s3', 'esp32c3']\nPREVIEW_TARGETS = ['esp32c5']\n")
        (tools / "cmake").mkdir()
        s3 = tools / "cmake/toolchain-esp32s3.cmake"
        c3 = tools / "cmake/toolchain-esp32c3.cmake"
        s3.write_text("set(_CMAKE_TOOLCHAIN_PREFIX xtensa-esp32s3-elf-)\n")
        c3.write_text("set(_CMAKE_TOOLCHAIN_PREFIX riscv32-esp-elf-)\n")
        entries = [dict(name=name, supported_targets=targets, license="test",
                        versions=[dict(status="recommended", name="gcc-test")])
                   for name, targets in (("riscv32-esp-elf", ["esp32s3", "esp32c3"]),
                                         ("xtensa-esp-elf", ["esp32s3"]))]
        (tools / "tools.json").write_text(json.dumps(dict(tools=entries)))
        self.assertEqual(target_toolchain(self.root, "esp32s3")["machine"], "xtensa-esp-elf")
        self.assertEqual(target_toolchain(self.root, "esp32c3")["machine"], "riscv32-esp-elf")
        with self.assertRaisesRegex(ValueError, "unsupported stable"):
            target_toolchain(self.root, "esp32c5")
        c3.write_bytes(s3.read_bytes())
        with self.assertRaisesRegex(ValueError, "disagrees"):
            target_toolchain(self.root, "esp32c3")

    def test_generated_nano_specs_are_portable_and_content_bound(self):
        def layout(root, content):
            project = root / "native-project"
            project.mkdir(parents=True)
            (project / "sdkconfig").write_text("CONFIG_LIBC_NEWLIB_NANO_FORMAT=y\n")
            build = root / "native-build"
            specs = build / "specs/nano.specs"
            specs.parent.mkdir(parents=True)
            specs.write_text(content)
            description = {"git_revision": "pinned", "project_version": "1.0.0", "target": "esp32c2"}
            (build / "project_description.json").write_text(json.dumps(description))
            flags = build / "toolchain"
            flags.mkdir()
            for name in ("cflags", "cxxflags", "asmflags"):
                (flags / name).write_text("-march=rv32imc_zicsr_zifencei\n")
            (flags / "ldflags").write_text(f'"--specs={specs}"\n-fno-rtti\n')
            return configuration_inputs(build, project, self.root / "sdk", True)

        from unittest.mock import patch
        with patch("xplat_engine.backends.native.input_audit.cmake_inputs", return_value="same"):
            first = layout(self.root / "first", "-lc_nano")
            self.assertEqual(first, layout(self.root / "elsewhere", "-lc_nano"))
            changed = layout(self.root / "changed", "-lc")
            self.assertEqual(first["toolchain_responses"], changed["toolchain_responses"])
            self.assertNotEqual(first["toolchain_specs"], changed["toolchain_specs"])

    def test_mixed_c_and_cpp_use_their_own_driver_and_declared_abi(self):
        tools = {"cc": self.root / "tool/bin/gcc", "cxx": self.root / "tool/bin/g++",
                 "machine": "riscv32-esp-elf", "sdk": self.root / "sdk"}
        plan = {"sources": ["project/start.c", "project/core.cpp"],
                "abi": {"isa": "rv32imc", "call_abi": "ilp32"}}
        flags = self.build / "toolchain/cxxflags"
        flags.parent.mkdir()
        flags.write_text("-march=rv32imc_zicsr_zifencei\n")
        rows = [{"directory": str(self.build), "file": str(self.root / name),
                 "output": str(i) + ".o", "arguments": [str(tools[role]), "@" + str(flags)]}
                for i, (name, role) in enumerate(zip(plan["sources"], ("cc", "cxx")))]
        commands = self.build / "compile_commands.json"
        commands.write_text(json.dumps(rows))
        units, _ = configured_units(plan, self.root, tools, self.build)
        self.assertEqual(list(units.values()), plan["sources"])
        flags.write_text("-march=rv32imac_zicsr_zifencei\n")
        with self.assertRaisesRegex(ValueError, "isa mismatch"):
            configured_units(plan, self.root, tools, self.build)
        flags.write_text("-march=rv32imc_zicsr_zifencei\n")
        with self.assertRaisesRegex(ValueError, "call_abi mismatch"):
            validate_isa(plan["abi"], tools["machine"], ["@" + str(flags), "-mabi=ilp32f"], self.build)
        rows[1]["arguments"][0] = str(tools["cc"])
        commands.write_text(json.dumps(rows))
        with self.assertRaisesRegex(ValueError, "undeclared compiler"):
            configured_units(plan, self.root, tools, self.build)

    def test_rejects_swapped_or_truncated_elf(self):
        path = self.root / "app.elf"
        for header in (b"\x7fELF", b"\x7fELF\x01\x01" + bytes(12) + bytes([94, 0])):
            path.write_bytes(header)
            with self.assertRaisesRegex(ValueError, "riscv32"):
                check_elf(path, "riscv32-esp-elf")
