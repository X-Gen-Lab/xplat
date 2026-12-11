"""Exercise the inputs of a third-party Python callback running a board tool."""
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from xplat_engine.infrastructure.toolchain import build_env
from xplat_engine.plugins.actions import PluginActions


class PluginInputTests(unittest.TestCase):
    def test_direct_board_command_and_external_calibration(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            stage = root / "stage"
            stage.mkdir()
            tool = root / "calibrate"
            tool.write_text('#!/bin/sh\nread -r gain < "$1"\nprintf "%s " "$gain"\n')
            tool.chmod(0o755)
            calibration = root / "gain"
            calibration.write_text("17\n")
            plugin = {"__name__": "sample_plugin"}
            exec('import os, subprocess\n'
                 'def run(plan, stage, env):\n'
                 '    return subprocess.check_output(["calibrate", os.environ["LAB_TABLE"]], env=env)'
                 ' + os.environ["LAB_MODE"].encode()\n', plugin)
            env = dict(os.environ, PATH=str(root) + os.pathsep + os.environ["PATH"],
                       LAB_TABLE=str(calibration), LAB_MODE="normal")
            with patch.dict(os.environ, env):
                declared = {"commands": {"calibrator": "calibrate"}, "files": {"table": calibration},
                            "environment": ["LAB_TABLE", "LAB_MODE"]}
                ready = PluginActions({"sample_plugin"}, ())
                before = ready.configure(declared)
                child = dict(build_env(), TZ="UTC")
                self.assertEqual(ready.call(plugin["run"], {}, stage, child), b"17 normal")
                for field, error in (("commands", "undeclared plugin command"),
                                     ("environment", "undeclared plugin environment")):
                    guard = PluginActions({"sample_plugin"}, ())
                    guard.configure({k: v for k, v in declared.items() if k != field})
                    with self.assertRaisesRegex(ValueError, error):
                        guard.call(plugin["run"], {}, stage, child)
                calibration.write_text("23\n")
                with self.assertRaisesRegex(ValueError, "changed during build"):
                    ready.call(plugin["run"], {}, stage, child)
                after = PluginActions({"sample_plugin"}, ()).configure(declared)
                self.assertNotEqual(before["files"], after["files"])
                self.assertEqual(before["commands"], after["commands"])

    def test_command_uses_the_child_process_search_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            stage = root / "stage"
            stage.mkdir()
            shim = root / "echo"
            shim.write_text("#!/bin/sh\nprintf 'registered command'\n")
            shim.chmod(0o755)
            with patch.dict(os.environ, PATH=str(root) + os.pathsep + os.environ["PATH"]):
                guard = PluginActions({"sample_plugin"}, ())
                guard.configure({"commands": {"echo": "echo"}})
                plugin = {"__name__": "sample_plugin"}
                exec('import subprocess\n'
                     'def run(plan, stage, env):\n'
                     '    return subprocess.check_output(["echo", "system command"], env=env)\n', plugin)
                with self.assertRaisesRegex(ValueError, "undeclared plugin command"):
                    guard.call(plugin["run"], {}, stage, {})
                self.assertEqual(guard.call(plugin["run"], {}, stage, build_env()), b"registered command")

    def test_unregistered_file_is_distinct_from_staged_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            stage = root / "stage"
            stage.mkdir()
            (root / "gain").write_text("23")
            plugin = {"__name__": "sample_plugin"}
            exec('def read(plan, stage, filename):\n'
                 '    return filename.read_text()\n', plugin)
            guard = PluginActions({"sample_plugin"}, ())
            guard.configure({})
            with self.assertRaisesRegex(ValueError, "undeclared plugin file"):
                guard.call(plugin["read"], {}, stage, root / "gain")
            (stage / "gain").write_text("17")
            self.assertEqual(guard.call(plugin["read"], {}, stage, stage / "gain"), "17")
