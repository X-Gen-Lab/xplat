"""Exercise the production entry point using an external streaming application."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]


class CommunicationTests(unittest.TestCase):
    def test_external_host_product_replays_stream_and_idle_deadline(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            project = root / "sensor"
            shutil.copytree(ROOT / "examples/communication", project)
            cli = [sys.executable, str(ROOT / "xplat.py")]
            out = root / "out"
            for command in ("configure", "build", "test"):
                args = [*cli, command, "--project", str(project / "project.json"),
                        "--target", "host", "--out-dir", str(out)]
                if command != "configure":
                    args.append("--locked")
                result = subprocess.run(args, cwd=project, capture_output=True, text=True, timeout=60)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            graph = json.loads((out / "current/composition.json").read_bytes())
            for capability in ("execution.work", "transport.stream", "time.monotonic", "gpio.activity"):
                self.assertEqual(graph["providers"][capability], "runtime.posix")
            self.assertIn("after-timeout", result.stdout)
            self.assertIn("bad-empty-crc", result.stdout)

    def test_freertos_rejects_a_profile_without_threads(self):
        result = subprocess.run([sys.executable, ROOT / "xplat.py", "configure", "--project",
                                 ROOT / "examples/communication/project.json", "--target", "g474-freertos",
                                 "--profile", "nano"], capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("threads", result.stderr)
        self.assertIn("nano", result.stderr)
