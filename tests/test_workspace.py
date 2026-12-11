"""Exercise the CLI as a consumer outside the platform checkout."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "xplat.py"


class WorkspaceTests(unittest.TestCase):
    def invoke(self, folder, *args, env=None):
        return subprocess.run([sys.executable, CLI, *args], cwd=folder, env=env,
                              capture_output=True, text=True)

    def test_init_to_locked_external_build(self):
        with tempfile.TemporaryDirectory() as parent:
            folder = Path(parent) / "demo"
            result = self.invoke(parent, "init", folder, "--name", "external-demo")
            self.assertEqual(result.returncode, 0, result.stderr)
            config = folder / "project.json"
            previous = config.read_bytes()
            self.assertNotEqual(self.invoke(folder, "init").returncode, 0)
            self.assertEqual(config.read_bytes(), previous)
            for command in (["configure"], ["build", "--locked"], ["test", "--locked"]):
                result = self.invoke(folder, *command)
                self.assertEqual(result.returncode, 0, result.stderr)
            current = folder / "build/host/current"
            plan = json.loads((current / "build-ir.json").read_text())
            self.assertEqual(plan["name"], "external-demo")
            self.assertTrue((current / "app.elf").is_file())

    def test_lists_and_missing_target_tools(self):
        with tempfile.TemporaryDirectory() as folder:
            for command in ("board", "target"):
                result = self.invoke(folder, command, "list")
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn("esp32-s3-devkitc-1", result.stdout)
                self.assertIn("native-owned", result.stdout)
            env = dict(os.environ, PATH=folder)
            env.pop("AVR_CC", None)
            for override, executable in (({}, "avr-gcc"), ({"AVR_CC": "no-avr-compiler"}, "no-avr-compiler")):
                result = self.invoke(folder, "doctor", "--target", "avr", env=dict(env, **override))
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(executable, result.stdout + result.stderr)
            result = self.invoke(folder, "doctor", "--target", "host")
            self.assertEqual(result.returncode, 0, result.stderr)

    def test_invalid_name_does_not_write_project(self):
        with tempfile.TemporaryDirectory() as folder:
            result = self.invoke(folder, "init", "--name", "invalid name")
            self.assertNotEqual(result.returncode, 0)
            self.assertFalse((Path(folder)/"project.json").exists())
