"""Check station scope, image ordering, port contention and cancellation boundaries."""
from argparse import Namespace
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

from xplat_engine.build import station
from xplat_engine.build.station import _commands, _lease, operate
from xplat_engine.verification.idf_device import flash, monitor_session


class WorkstationTests(unittest.TestCase):
    def test_explicit_target_and_device_are_required_before_io(self):
        with tempfile.TemporaryDirectory() as tmp:
            args = Namespace(command="flash", out_dir=Path(tmp), timeout=30, port="/dev/ttyLAB", device="guess")
            with self.assertRaisesRegex(ValueError, "base MAC"):
                operate(args)
            args.port = "auto"
            with self.assertRaisesRegex(ValueError, "serial port"):
                operate(args)

    def test_port_lock_refuses_a_second_operator_and_recovers(self):
        with _lease("test-virtual-port"):
            with self.assertRaisesRegex(ValueError, "in use"), _lease("test-virtual-port"):
                self.fail("second lease was granted")
        with _lease("test-virtual-port"):
            with _lease("test-second-port"):
                with self.assertRaisesRegex(ValueError, "in use"), _lease("test-second-port"):
                    self.fail("second port was not held")

    def test_vendor_invocations_are_bound_to_chip_and_plan(self):
        plan = dict(flash_settings=dict(flash_mode="dio", flash_freq="80m", flash_size="4MB"),
                    images=[dict(offset=0, file="bootloader.bin"), dict(offset=65536, file="app.bin")])
        target = dict(chip="esp32c3", port="/dev/ttyTEST", device="02:00:00:00:00:01", action="flash")
        argv = _commands(target, plan, "riscv32-esp-elf-", "/usr/bin/python3")
        self.assertEqual(argv[3:6], [target["port"], target["device"], target["chip"]])
        self.assertEqual(argv[-4:], ["0x0", "bootloader.bin", "0x10000", "app.bin"])
        target.update(action="debug", interface="builtin", device="test-probe")
        argv = _commands(target, plan, "riscv32-esp-elf-", "python")
        self.assertIn("esp32c3-builtin.cfg", argv[-1])
        self.assertIn("adapter serial test-probe", argv[-1])
        target.update(device="not a serial")
        with self.assertRaisesRegex(ValueError, "adapter serial"):
            _commands(target, plan, "riscv32-esp-elf-", "python")

    def test_device_checks_capacity_and_identity_before_vendor_write(self):
        vendor = Mock()
        device = vendor.detect_chip.return_value
        device.CHIP_NAME = "ESP32-C3"
        device.read_mac.return_value = bytes.fromhex("020000000001")
        device.secure_download_mode = False
        device.get_secure_boot_enabled.return_value = False
        device.get_flash_encryption_enabled.return_value = False
        args = ["/dev/ttyTEST", "02:00:00:00:00:01", "esp32c3", ["--flash_size", "4MB", "0x0", "test.bin"]]
        with patch.dict(sys.modules, esptool=vendor):
            for size in ("8MB", "2MB", None):
                vendor.detect_flash_size.return_value = size
                with self.subTest(size=size), self.assertRaisesRegex(ValueError, "capacity"):
                    flash(*args)
                vendor.main.assert_not_called()
            vendor.detect_flash_size.return_value = "4MB"
            with self.assertRaisesRegex(ValueError, "base MAC"):
                flash(args[0], "02:00:00:00:00:02", *args[2:])
            device.get_secure_boot_enabled.return_value = True
            with self.assertRaisesRegex(ValueError, "protected"):
                flash(*args)
            vendor.main.assert_not_called()
            device.get_secure_boot_enabled.return_value = False
            flash(*args)
            vendor.main.assert_called_once_with(["--chip", args[2], "--port", args[0], "write_flash", *args[3]],
                                                 esp=device)
            self.assertEqual(device._port.close.call_count, 6)

    def test_monitor_requires_open_and_rejects_disconnect_or_wrong_usb_serial(self):
        port = Namespace(device="/dev/ttyTEST", serial_number="LAB")

        class BaseReader:
            def open_serial(self, reset):
                if reset:
                    raise AssertionError("monitor must not reset the device on open")

            def run(self):
                self.open_serial(reset=False)
                self._wait_for_reconnect(OSError("unplugged"))

        def caller():
            vendor.SerialReader().run()
            raise SystemExit(0)

        vendor = Namespace(SerialReader=BaseReader, GDBHelper=object, main=caller)
        args = [vendor, lambda: [port], port.device, "LAB", []]
        with self.assertRaisesRegex(OSError, "disconnected"):
            monitor_session(*args)
        self.assertIs(vendor.SerialReader, BaseReader)
        vendor.main = lambda: None
        with self.assertRaisesRegex(OSError, "never opened"):
            monitor_session(*args)
        port.serial_number = "SWAPPED"
        with self.assertRaisesRegex(ValueError, "USB serial"):
            monitor_session(*args)

    def test_helper_and_included_openocd_scripts_are_operation_inputs(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            helper = root / "helper.py"
            helper.write_text("version = 1\n")
            spec = {"action": "flash", "command": [sys.executable, "-I", str(helper)]}
            before = station._tool_inputs(spec, os.environ)
            helper.write_text("version = 2\n")
            self.assertNotEqual(before, station._tool_inputs(spec, os.environ))

            (root / "bin").mkdir()
            for name in ("openocd", "chip-gdb"):
                executable = root / "bin" / name
                executable.write_text("#!/bin/sh\nexit 1\n")
                executable.chmod(0o755)
            env = dict(os.environ, PATH=str(root / "bin"))
            spec = {"action": "debug", "interface": "builtin", "chip": "esp32c3"}
            with self.assertRaisesRegex(ValueError, "esp32c3-builtin.cfg"):
                station._debug_paths(spec, "chip-", env)
            scripts = root / "share/openocd/scripts"
            (scripts / "board").mkdir(parents=True)
            (scripts / "board/esp32c3-builtin.cfg").write_text("source [find included.tcl]\n")
            (scripts / "included.tcl").write_text("set _MODE 1\n")
            spec["debug"] = station._debug_paths(spec, "chip-", env)
            before = station._tool_inputs(spec, env)
            (scripts / "included.tcl").write_text("set _MODE 2\n")
            after = station._tool_inputs(spec, env)
            self.assertEqual(before["config_sha256"], after["config_sha256"])
            self.assertNotEqual(before["scripts_sha256"], after["scripts_sha256"])

    def test_execution_reprobes_native_inputs_and_requires_a_connection_marker(self):
        spec = dict(action="debug", command=["gdb"], tools={}, timeout=1, debug={"scripts": ""}, scripts={})
        bundle = {"ir": {}, "lock": {"tools": {"sdk": "selected"}}, "manifest": {"files": {}}}
        with tempfile.TemporaryDirectory() as tmp, patch.object(station, "probe") as probe, \
                patch.object(station, "run_observer") as run, patch.object(station, "_tool_inputs") as inputs:
            def attempt():
                station._run(spec, None, bundle, {}, Path(tmp))

            probe.return_value = ({}, {"sdk": "changed"})
            with self.assertRaisesRegex(ValueError, "workstation SDK"):
                attempt()
            probe.return_value = ({}, {"sdk": "selected"})
            inputs.return_value = {"tool": "changed"}
            with self.assertRaisesRegex(ValueError, "tool inputs changed"):
                attempt()
            run.assert_not_called()
            inputs.return_value = {}
            with self.assertRaisesRegex(ValueError, "did not establish"):
                attempt()
            run.assert_called_once()

    def test_no_io_on_scope_drift_and_cancellation_has_a_receipt(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(station, "_firmware") as firmware, \
                patch.object(station, "_run") as run, patch.object(station, "installation_for", return_value=None):
            root = Path(tmp)
            (root / ".xplat-build.lock").touch()
            args = Namespace(command="flash", target="esp32c3-idf", port="/dev/null", device="02:00:00:00:00:01",
                             timeout=30, out_dir=root, execute=None)
            ir = {"build": {"config": {}}, "board": "test", "revision": "v1"}
            bundle = {"ir": ir, "lock": {"tools": {"sdk_toolchain": {"prefix": "example-"}}}}
            plan = dict(chip="esp32c3", flash_settings=dict(flash_mode="dio", flash_freq="80m", flash_size="4MB"),
                        images=[dict(offset=0, file="bootloader.bin")])
            firmware.return_value = (root, bundle, plan)
            token = operate(args)["sha256"]
            args.execute = "0" * 64
            with self.assertRaisesRegex(ValueError, "scope differs"):
                operate(args)
            run.assert_not_called()
            args.execute = token
            run.side_effect = KeyboardInterrupt
            with self.assertRaises(KeyboardInterrupt):
                operate(args)
            receipts = [json.loads(path.read_bytes()) for path in (root / "operations").glob("*.json")]
            self.assertEqual(sorted(item["state"] for item in receipts), ["CANCELLED", "FAILED"])

    @unittest.skipUnless(shutil.which("riscv32-esp-elf-gdb") or shutil.which("gdb"), "requires GDB")
    def test_real_gdb_refuses_failed_local_pipe_without_openocd_or_a_board(self):
        gdb = shutil.which("riscv32-esp-elf-gdb") or shutil.which("gdb")
        scripts = station._debug_scripts("target extended-remote | /usr/bin/false")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name, text in scripts.items():
                (root / name).write_text(text)
            result = subprocess.run([gdb, "-nx", "-x", "connect.gdb", "-x", "require.gdb"],
                                    stdin=subprocess.DEVNULL, cwd=root, capture_output=True, timeout=15)
            self.assertNotEqual(result.returncode, 0)
            self.assertFalse((root / "xplat-connected").exists())
