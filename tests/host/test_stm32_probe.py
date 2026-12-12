"""Check read-only STM32 plans without connecting to a physical probe."""
from argparse import Namespace
from contextlib import redirect_stderr
from io import StringIO
import struct
import unittest

from xplat_engine.build.stm32_probe import _adapter, flash_window
from xplat_engine.catalog.paths import platform_root
from xplat_engine.cli.station import main
from xplat_engine.model.build import read_json
from xplat_engine.resolver.cortex_layout import partition_layout


class ProbeTests(unittest.TestCase):
    def setUp(self):
        hardware = platform_root() / "platform/hardware"
        part = read_json(hardware / "parts/stm32f407vgt6.json")
        self.profile = read_json(hardware / "stm32-probes.json")["parts"][part["id"]]
        hw = dict(memory=part["memory"], core=dict(capabilities={}))
        parts = dict(boot=dict(offset=0, size=65536), app=dict(offset=65536, size=65536))
        layout = partition_layout(dict(partitions=parts), "app", hw, "sram1")
        self.ir = dict(image="app", hardware=hw, build=dict(layout=layout))
        self.usage = dict(initial_msp=0x2001c000, reset_vector=0x08010041,
                          vector_base=0x08010000, binary_extent_bytes=256)
        self.data = struct.pack("<II", 0x2001c000, 0x08010041) + bytes(248)
        self.spec = dict(board="stm32f407vg-ref", payload=flash_window(self.ir, self.usage, self.data, "app"))
        self.serial = "ABCD123400001234ABCD1234"

    def test_plan_covers_only_the_selected_physical_sector(self):
        spec = self.spec["payload"]
        self.assertEqual((spec["erase_start"], spec["erase_end_exclusive"]), (0x08010000, 0x08020000))
        for probe in ("openocd", "cubeprogrammer", "jlink"):
            files = {}
            serial = "123456789" if probe == "jlink" else self.serial
            args = Namespace(probe=probe, command="flash", device=serial)
            cmd = _adapter(args, self.profile, self.spec, files)
            emitted = " ".join(cmd) + files.get("flash.jlink", b"").decode()
            self.assertIn(serial, emitted)
            self.assertIn("0x08010000", emitted)
            self.assertIn("app.bin", emitted)
            self.assertIn("-v" if probe == "cubeprogrammer" else "verify", emitted.lower())

    def test_reject_stale_role_extent_vectors_and_layout(self):
        for data, role in ((self.data, "boot"), (bytes(256), "app"), (self.data[:-1], "app")):
            with self.assertRaises(ValueError):
                flash_window(self.ir, self.usage, data, role)
        usage = dict(self.usage, initial_msp=0x20000000)
        with self.assertRaisesRegex(ValueError, "vectors"):
            flash_window(self.ir, usage, struct.pack("<I", usage["initial_msp"]) + self.data[4:], "app")
        self.ir["build"]["layout"]["origin"] = 0x08000000
        with self.assertRaisesRegex(ValueError, "layout"):
            flash_window(self.ir, self.usage, self.data, "app")

    def test_models_and_adapter_identifiers_are_scoped(self):
        for probe in ("openocd", "jlink", "cubeprogrammer", "renode"):
            with self.assertRaises(ValueError):
                _adapter(Namespace(probe=probe, command="debug", device="auto"), self.profile, self.spec, {})
        args = Namespace(probe="renode", command="debug", device=self.spec["board"])
        with self.assertRaisesRegex(ValueError, "matching board"):
            _adapter(args, self.profile, self.spec, {})
        args.command = "flash"
        with self.assertRaisesRegex(ValueError, "only supports"):
            _adapter(args, self.profile, self.spec, {"board.repl": b""})

    def test_cli_rejects_execution_before_reading_any_firmware(self):
        for command in ("flash", "debug"):
            with redirect_stderr(StringIO()) as err, self.assertRaises(SystemExit):
                main(command, ["--target", "f407-cube", "--out-dir", "/no-output", "--device", self.serial,
                               "--probe", "openocd", "--execute", "a" * 64])
            self.assertIn("do not accept --execute", err.getvalue())
