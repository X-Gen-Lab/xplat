"""Exercise the same tool input preflight as the hosted bootstrap."""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[2]
BOOTSTRAP = Path("engineering/ci/ci/native-environment.sh")
TOOLS = BOOTSTRAP.with_name("esp-idf-tools.json")


class NativeBootstrapTests(unittest.TestCase):
    def test_pinned_inputs_resolve_from_an_external_directory(self):
        with tempfile.TemporaryDirectory() as scratch:
            for framework in ("esp-idf", "zephyr"):
                with self.subTest(framework=framework):
                    result = subprocess.run(
                        ["bash", ROOT / BOOTSTRAP, framework, "--check-inputs"],
                        cwd=scratch, capture_output=True, text=True,
                    )
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertIn(framework, result.stdout)
            self.assertEqual(list(Path(scratch).iterdir()), [])

    def test_missing_tool_manifest_prevents_installation(self):
        with tempfile.TemporaryDirectory() as scratch:
            checkout = Path(scratch) / "checkout"
            script = checkout / BOOTSTRAP
            script.parent.mkdir(parents=True)
            shutil.copyfile(ROOT / BOOTSTRAP, script)
            output = Path(scratch) / "sdk"
            result = subprocess.run(
                ["bash", script, "esp-idf", output], cwd=scratch, capture_output=True, text=True,
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(TOOLS.name, result.stderr)
            self.assertFalse(output.exists())
