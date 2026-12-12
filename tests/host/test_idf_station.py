"""Check station scope, image ordering, port contention and cancellation boundaries."""
from argparse import Namespace
from pathlib import Path
import tempfile
import unittest

from xplat_engine.build.station import _commands, _lease, operate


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
