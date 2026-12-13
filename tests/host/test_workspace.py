"""Exercise the CLI as a consumer outside the platform checkout."""
import json
import os
from pathlib import Path
import select
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

from xplat_engine.verification import process
from xplat_engine.verification.process import ExecutionInterrupted, observer_output, test_process as observe_process

ROOT = Path(__file__).resolve().parents[2]
CLI = ROOT / "xplat.py"


class WorkspaceTests(unittest.TestCase):
    def invoke(self, folder, *args, env=None):
        return subprocess.run([sys.executable, CLI, *args], cwd=folder, env=env,
                              capture_output=True, text=True)

    def test_platform_failure_preserves_help_and_revokes_test_eligibility(self):
        with tempfile.TemporaryDirectory() as parent:
            env = dict(os.environ, XPLAT_ROOT=str(Path(parent) / "absent"))
            for argv in ([], ["sdk"], ["doctor"], ["test"], ["resolve"], ["idf", "prepare"], ["verify"]):
                result = self.invoke(parent, *argv, "--help", env=env)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn("usage:", result.stdout)
            self.assertEqual(self.invoke(parent, "sdk", "list", env=env).returncode, 0)
            self.assertEqual(self.invoke(parent, "init").returncode, 0)
            self.assertEqual(self.invoke(parent, "test").returncode, 0)
            failed = self.invoke(parent, "test", "--locked", env=env)
            self.assertNotEqual(failed.returncode, 0)
            self.assertIn("unset XPLAT_ROOT", failed.stderr)
            self.assertNotEqual(self.invoke(parent, "verify", "--require-test").returncode, 0)
            self.assertEqual(self.invoke(parent, "test", "--locked").returncode, 0)
            self.assertEqual(self.invoke(parent, "verify", "--require-test").returncode, 0)
            bundle = Path(env["XPLAT_ROOT"])
            bundle.mkdir()
            (bundle / "platform").symlink_to(ROOT / "platform", target_is_directory=True)
            (bundle / "VERSION").write_text("999.0.0\n")
            self.assertIn("VERSION", self.invoke(parent, "verify", "--require-test", env=env).stderr)

    def test_doctor_uses_resolved_target_and_keeps_explicit_override(self):
        with tempfile.TemporaryDirectory() as parent:
            project = Path(parent) / "esp"
            result = self.invoke(parent, "init", project, "--template", "esp-idf")
            self.assertEqual(result.returncode, 0, result.stderr)
            env = dict(os.environ, IDF_PATH=str(project / "missing-sdk"), XPLAT_SDK_HOME=str(project / "empty"))
            explicit = self.invoke(project, "doctor", "--target", "esp32c3-idf", env=env)
            self.assertNotEqual(explicit.returncode, 0)
            self.assertIn("esp-idf", explicit.stderr)
            for cwd, args in ((project, []), (parent, ["--project", project / "project.json"])):
                result = self.invoke(cwd, "doctor", *args, env=env)
                self.assertEqual(result.returncode, explicit.returncode)
                self.assertEqual(result.stderr, explicit.stderr)
            override = self.invoke(project, "doctor", "--target", "host", env=env)
            self.assertIn("expected .c", override.stderr)
            self.assertIn("TARGET host ", self.invoke(parent, "doctor", env=env).stdout)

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

    def test_nonobject_project_revokes_previous_test_and_keeps_the_image(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            for command in (("init", "--template", "host"), ("test",)):
                result = self.invoke(root, *command)
                self.assertEqual(result.returncode, 0, result.stderr)
            out = root / "build/host"
            image = (out / "current").resolve(strict=True)
            proof = out / ".xplat-tested-image.json"
            attempt = proof.with_suffix(".attempt.json")
            self.assertTrue(proof.is_file())
            self.assertTrue(attempt.is_file())
            (root / "project.json").write_text("[]\n")
            for command in (("test",), ("configure",), ("target", "list", "--project", "project.json"),
                            ("component", "list")):
                result = self.invoke(root, *command)
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertIn("expected an object", result.stderr)
                self.assertNotIn("Traceback", result.stderr)
            self.assertFalse(proof.exists())
            self.assertFalse(attempt.exists())
            self.assertEqual((out / "current").resolve(strict=True), image)

    def test_inventory_rejects_unsupported_target_filter_and_invalid_module(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            result = self.invoke(root, "hardware", "list", "--target", "missing-target")
            self.assertEqual(result.returncode, 2)
            self.assertIn("unrecognized arguments", result.stderr)
            platform = root / "platform"
            for directory in ("profiles", "targets", "components"):
                (platform / directory).mkdir(parents=True)
            (platform / "profiles/host.json").write_text("{}")
            (platform / "components/component.json").write_text('{"schema": 2, "kind": "component"}')
            result = self.invoke(root, "component", "list", env=dict(os.environ, XPLAT_ROOT=folder))
            self.assertEqual(result.returncode, 1)
            self.assertIn("component.json fields: missing", result.stderr)
            self.assertNotIn("Traceback", result.stderr)

    def test_sigterm_cancels_the_active_host_observer(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            self.assertEqual(self.invoke(root, "init", "--template", "host").returncode, 0)
            (root / "main.c").write_text(
                '#include <stdio.h>\n#include <unistd.h>\n'
                'int main(void) { printf("%ld\\n", (long)getpid()); fflush(stdout); sleep(5); return 0; }\n'
            )
            with subprocess.Popen([sys.executable, CLI, "test"], cwd=root, text=True,
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE) as command:
                try:
                    self.assertTrue(select.select([command.stdout], [], [], 15)[0], "observer did not start")
                    pid = int(command.stdout.readline())
                    command.send_signal(signal.SIGTERM)
                    self.assertEqual(command.wait(timeout=3), 128 + signal.SIGTERM)
                    self.assertIn("execution interrupted by SIGTERM", command.stderr.read())
                    with self.assertRaises(ProcessLookupError):
                        os.kill(pid, 0)
                finally:
                    if command.poll() is None:
                        command.kill()
            self.assertFalse((root / "build/host/.xplat-tested-image.json").exists())

    def test_signal_delivered_during_observer_startup_reaps_child(self):
        original_popen = process._ObserverProcess
        previous_handler = signal.getsignal(signal.SIGINT)
        children = []

        def start(*args, **options):
            child = original_popen(*args, **options)
            children.append(child)
            signal.raise_signal(signal.SIGINT)
            return child

        with patch.object(process, "_ObserverProcess", side_effect=start):
            with self.assertRaises(ExecutionInterrupted):
                with observe_process([sys.executable, "-c", "import time; time.sleep(3)"]):
                    self.fail("the canceled observer entered the test body")
        self.assertEqual([child.poll() for child in children], [-signal.SIGKILL])
        self.assertEqual(signal.getsignal(signal.SIGINT), previous_handler)

    def test_successful_observer_cleans_up_a_sleeping_helper(self):
        code = (
            "import subprocess, sys; "
            "child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(5)'], "
            "stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL); print(child.pid)"
        )
        pid = int(observer_output([sys.executable, "-c", code], timeout=3))
        state_file = Path("/proc") / str(pid) / "stat"
        until = time.monotonic() + 2
        while time.monotonic() < until:
            try:
                state = state_file.read_text().rsplit(") ", 1)[1].split()[0]
            except (FileNotFoundError, ProcessLookupError):
                return
            if state == "Z":
                return
            time.sleep(0.01)
        self.fail("observer helper stayed alive after the successful exit")
