"""Use each installed public component in isolation outside the checkout."""
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
NAMES = ("crc16", "codec", "ringbuffer", "fsm", "logger")


class FoundationInstallTest(unittest.TestCase):
    def test_disabled_logging_emits_no_sink_or_argument_references(self):
        source = """
#include "xplat_logger.h"
extern xplat_logger *external_logger(void);
extern uint16_t external_value(void);
int main(void) {
    XPLAT_LOG(external_logger(), XPLAT_LOG_INFO, 1, external_value());
    return 0;
}
"""
        with tempfile.TemporaryDirectory() as scratch:
            main = Path(scratch) / "main.c"
            main.write_text(source)
            command = ["cc", "-std=c99", "-O0", "-I", ROOT / "platform/sdk/include",
                       main, "-o", Path(scratch) / "app"]
            subprocess.run(command, check=True)
            enabled = subprocess.run([*command, "-DXPLAT_LOG_ENABLED=1"],
                                     capture_output=True, text=True)
            self.assertNotEqual(enabled.returncode, 0)
            self.assertIn("external_logger", enabled.stderr)
            self.assertIn("external_value", enabled.stderr)

    def test_standalone_consumers(self):
        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch)
            prefix = root / "prefix"
            subprocess.run(["make", "-C", ROOT / "sdk", "install",
                            f"DESTDIR={root}", "PREFIX=/prefix"], check=True)
            for name in NAMES:
                with self.subTest(component=name):
                    component_id = "foundation." + name
                    manifest = ROOT / "components" / component_id / "component.json"
                    metadata = json.loads(manifest.read_text())
                    self.assertEqual(metadata["id"], component_id)
                    self.assertEqual(metadata["version"], "0.1.0")
                    self.assertEqual(metadata["requires"], {})
                    consumer = root / name
                    consumer.mkdir()
                    header = f"xplat_{name}.h"
                    shutil.copy2(prefix / "include" / header, consumer / header)
                    shutil.copy2(ROOT / "platform/sdk/tests" / f"{name}_test.c", consumer / "main.c")
                    subprocess.run(["cc", "-std=c99", "-Os", "-Wall", "-Wextra", "-Werror",
                                    "main.c", "-o", "app"], cwd=consumer, check=True)
                    subprocess.run([consumer / "app"], cwd=consumer, check=True)
            # Exercise both protocol instances using the installed library and
            # the public header, without adding the checkout to the include path.
            shutil.copy2(ROOT / "platform/sdk/tests/link_contracts.c", root / "contract.c")
            subprocess.run(["cc", "-std=c99", "-I", prefix / "include", "contract.c",
                            "-L", prefix / "lib", "-lxplat_link", "-o", "contract"],
                           cwd=root, check=True)
            subprocess.run([root / "contract"], cwd=root, check=True)


if __name__ == "__main__":
    unittest.main()
