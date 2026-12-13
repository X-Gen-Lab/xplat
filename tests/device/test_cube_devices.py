"""Exercise device contracts on Host separately from SDK and MCU checks."""
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]


class DeviceContracts(unittest.TestCase):
    def exercise(self, name, paths, *sources, runs=((),)):
        with tempfile.TemporaryDirectory() as tmp:
            image = Path(tmp) / name
            subprocess.run(["gcc", "-std=c99", "-Wall", "-Wextra", "-Werror", "-pedantic",
                            *["-I" + p for p in paths], "-Itests/device/cube",
                            f"tests/device/cube/{name}.c", *sources, "-o", image],
                           cwd=ROOT, check=True)
            for args in runs:
                subprocess.run([image, *args], timeout=5, check=True)

    def test_gpio_order_context_and_lifecycle(self):
        self.exercise("output", ["platform/contracts/device/output"],
                      "platform/providers/device/cube-output/src/output.c")

    def test_cooperative_wrap_overrun_and_reentry(self):
        self.exercise("cooperative", ["platform/contracts/execution/periodic", "tests/device/cooperative"],
                      "platform/providers/runtime/cortex-coop/src/periodic.c")

    def test_motor_control_deadline_fault_latch_lease_and_two_axes(self):
        self.exercise("motor", ["platform/contracts/device/motor",
                                "platform/providers/device/g4-motor/include"],
                      "platform/providers/device/g4-motor/src/loop.c")

    def test_can_frame_format_identifiers_and_exact_dlc(self):
        self.exercise("can", ["platform/contracts/device/can"])

    def test_inactive_flash_bank_erasure_programming_and_relock_failures(self):
        self.exercise("staging", ["platform/contracts/device/staging", "tests/device/flash"],
                      "platform/providers/device/g4-staging/src/staging.c",
                      runs=[(case,) for case in ("ok", "unlock", "lock", "erase", "dirty", "program", "verify")])

    def test_explicit_reconnect_after_motor_fault(self):
        self.exercise("robot_motor", ["products/stm32-robot-controller/endpoint",
                                      "products/stm32-robot-controller/protocol",
                                      "platform/components/foundation.fsm/include",
                                      "platform/components/adapters/link-v1/include",
                                      "platform/providers/service/xlink-velocity/include",
                                      "platform/contracts/device/staging", "platform/contracts/device/motor",
                                      "platform/providers/device/g4-motor/include"],
                      "products/stm32-robot-controller/motor/motor.c", "platform/providers/device/g4-motor/src/loop.c")
