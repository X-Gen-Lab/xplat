"""Ensure model declarations, flash files and UART permissions remain explicit."""
from hashlib import sha256
import json
from pathlib import Path
import runpy
import tempfile
import unittest

from xplat_engine.verification.receipts import validate_report
from xplat_engine.verification.executors.esp_qemu import execute, model_tools


PROBE = Path(__file__).resolve().parents[2] / "platform/providers/native/esp-idf/tests/qemu_probe.py"


class EspQemuTests(unittest.TestCase):
    def test_receipts_bind_the_exact_machine_tools_console_and_every_vector(self):
        key = "project/vectors.json"
        source = json.dumps({"schema": 1, "vectors": [
            {"id": "bad", "payload": None, "wire": "00"}, {"id": "good", "payload": "", "wire": "7e 00"}]})
        digest = sha256(source.encode()).hexdigest()
        plan = {"build": {"config": {"board": "esp32s3", "framework": "esp-idf"}}, "abi": {"soc_id": "esp32s3"},
                "test": {"executor": "esp-qemu", "expect": "Gateway ready", "files": {"vectors": key}},
                "inputs": {key: digest}}
        tools = {"executor": {"machine": "esp32s3", "version": "QEMU", "rom": "a"*64, "qemu": "b"*64}}
        events = [{"console": "Gateway ready nodes=3"}, {"case": "bad", "echo": "", "quiet_ms": 400},
                  {"case": "good", "echo": "7e00"}]
        report = {"level": "model", "model": "esp32s3", "exit_code": 0, "observations": events,
                  "application": {"state": "running", "post_observation_ms": 500, "fault_or_restart": False},
                  "model_version": "QEMU", "rom_sha256": "a"*64, "qemu_sha256": "b"*64,
                  "vector_source": source, "vector_sha256": digest}
        validate_report(report, plan=plan, require_status=True, tools=tools)
        for changed in ({"application": {}}, {"model": "esp32c3"}, {"rom_sha256": "c"*64}, {"qemu_sha256": None},
                        {"model_version": "other"}, {"vector_source": source + " "}, {"vector_sha256": None},
                        {"observations": events[:1]}, {"observations": [events[0], events[2], events[1]]},
                        {"observations": [{"console": "boot"}, *events[1:]]},
                        {"observations": [*events[:2], {"case": "good", "echo": "7e01"}]}):
            with self.subTest(changed=changed), self.assertRaises(ValueError):
                validate_report({**report, **changed}, plan=plan, require_status=True, tools=tools)
        with self.assertRaises(ValueError):
            validate_report(report, plan=plan, require_status=True, tools={})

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

    def test_early_success_cannot_hide_fault_reboot_or_wrong_termination(self):
        state = runpy.run_path(str(PROBE))["application_state"]
        ready = "Calling app_main()\nXPLAT PASS fixture\n"
        done = ready + "Returned from app_main()\n"
        self.assertIsNone(state(ready, "returned"))
        self.assertIn("XPLAT PASS", state(ready, "running"))
        self.assertIn("Returned from app_main()", state(done, "returned"))
        with self.assertRaisesRegex(RuntimeError, "resident"):
            state(done, "running")
        for suffix in ("abort() was called at PC", "Guru Meditation Error: Core 0", "rst:0x3", ready):
            for prefix in (ready, done):
                with self.assertRaisesRegex(RuntimeError, "fault or restart"):
                    state(prefix + suffix, "returned")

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
