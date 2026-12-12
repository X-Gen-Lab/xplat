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

    def test_each_offline_mount_failure_stops_the_worker(self):
        # Exercise the actual shell checks without requiring Docker in unit tests.
        script = (ROOT / BOOTSTRAP.with_name("run-native-offline.sh")).read_text()
        checks = script.split('test "$(id -u)" != 0\n', 1)[1].split("test ! -e /var/run/docker.sock", 1)[0]
        oracle = """
        test() {
            [[ "$*" != "$failed_check" ]]
        }
        """
        for failed in ("", "! -w /opt", "! -w /src", "! -w /usr", "! -w /relocated", "-w /out"):
            with self.subTest(failed=failed):
                command = 'failed_check="$1"\n' + oracle + checks + '\necho started'
                run = subprocess.run(["bash", "-euc", command, "mount-check", failed], text=True, capture_output=True)
                self.assertEqual(run.returncode, 1 if failed else 0, run.stderr)
                self.assertEqual(run.stdout.strip(), "" if failed else "started")
