"""Ensure model declarations, flash files and UART permissions remain explicit."""
import json
from pathlib import Path
import runpy
import tempfile
import unittest

from xplat_engine.verification.executors.esp_qemu import execute, model_tools


PROBE = Path(__file__).resolve().parents[2] / "platform/providers/native/esp-idf/tests/qemu_probe.py"


class EspQemuTests(unittest.TestCase):
    def test_no_model_for_unlisted_chip(self):
        with self.assertRaisesRegex(ValueError, "no Espressif QEMU model"):
            model_tools("esp32c6", {"PATH": ""})

    def test_requires_nonempty_output_and_uart_access(self):
        plan = {"build": {"config": {"board": "esp32c3", "framework": "esp-idf"}},
                "abi": {"soc_id": "esp32c3"}, "test": {"executor": "esp-qemu", "files": {"probe": ""}}}
        with self.assertRaisesRegex(ValueError, "console line"):
            execute(plan, Path("image"), None, {})
        plan["test"]["expect"] = "BUSINESS OK"
        with self.assertRaisesRegex(ValueError, "fixture permissions"):
            execute(plan, Path("image"), None, {})
        plan["verification"] = {"id": "fixture.esp-qemu", "scope": "model",
                                "shared": {"uart.UART0": {"access": "observe"}}, "owns": []}
        plan["test"]["files"]["vectors"] = "vectors"
        with self.assertRaisesRegex(ValueError, "uart-peer"):
            execute(plan, Path("image"), None, {})

    def test_flash_image_honors_capacity_nested_paths_and_offsets(self):
        flash_image = runpy.run_path(str(PROBE))["flash_image"]
        with tempfile.TemporaryDirectory() as work:
            folder = Path(work)
            (folder / "sub").mkdir()
            (folder / "sub/data.bin").write_bytes(b"data")
            manifest = folder / "flasher_args.json"

            def read(files):
                manifest.write_text(json.dumps(dict(flash_settings={"flash_size": "4MB"}, flash_files=files)))
                return flash_image(folder)

            flash = read({"0x100": "sub/data.bin"})
            self.assertEqual(len(flash), 4 * 1024 * 1024)
            self.assertEqual(flash[255:261], b"\xffdata\xff")
            for files in ({"0x100": "sub/data.bin", "0x103": "sub/data.bin"},
                          {"0x3ffffd": "sub/data.bin"}, {"0": "../data.bin"}):
                with self.assertRaises(ValueError):
                    read(files)
