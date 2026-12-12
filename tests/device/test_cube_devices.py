"""Exercise device contracts on Host separately from SDK and MCU checks."""
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]


class DeviceContracts(unittest.TestCase):
    def exercise(self, name, paths, *sources):
        with tempfile.TemporaryDirectory() as tmp:
            image = Path(tmp) / name
            subprocess.run(["gcc", "-std=c99", "-Wall", "-Wextra", "-Werror", "-pedantic",
                            "-Itests/device/cube", *["-I" + p for p in paths],
                            f"tests/device/cube/{name}.c", *sources, "-o", image],
                           cwd=ROOT, check=True)
            subprocess.run([image], timeout=5, check=True)

    def test_gpio_order_context_and_lifecycle(self):
        self.exercise("output", ["platform/contracts/device/output"],
                      "platform/providers/device/cube-output/src/output.c")
