"""Common gateway contract vectors, independent of toolchain and model provisioning."""
from pathlib import Path
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[2]
MODULE = ROOT / "products/esp-robot-gateway/gateway"
COMPONENTS = ROOT / "platform/components"


class RobotGatewayContracts(unittest.TestCase):
    def test_configuration_integrity_sessions_wrap_restart_and_timeout(self):
        with tempfile.TemporaryDirectory() as tmp:
            binary = Path(tmp) / "gateway"
            subprocess.run(["gcc", "-std=c99", "-Wall", "-Wextra", "-Werror", "-pedantic",
                            "-I", COMPONENTS / "adapters/link-v1/include",
                            "-I", COMPONENTS / "foundation.crc16/include",
                            "-I", COMPONENTS / "foundation.codec/include",
                            COMPONENTS / "adapters/link-v1/src/xplat_link.c",
                            MODULE / "gateway.c", MODULE / "contract.c", "-o", binary], check=True)
            subprocess.run([binary], check=True, timeout=5)
