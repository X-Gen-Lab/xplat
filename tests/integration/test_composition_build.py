"""Build a resolved file closure and exercise publication and lock boundaries."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from xplat_engine import build as backend
from xplat_engine.model.build import IR_FORMAT
from xplat_engine.verification.executors import host
from xplat_engine.verification.images import inspect_bundle, inspect_output
from xplat_engine.verification.receipts import validate_report


ROOT = Path(__file__).resolve().parents[2]


class CompositionBuildTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="xplat compose ")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.out = self.root / "build with spaces"
        self.project = self.root / "project.json"
        self.project.write_text("{}")
        self.main = self.root / "main.c"
        self.main.write_text('#include "selected.h"\nint main(void) {return check();}\n')
        self.header = self.root / "public" / "selected.h"
        self.header.parent.mkdir()
        self.header.write_text("int check(void);\n")
        self.provider = self.root / "check.c"
        self.provider.write_text("int check(void) {return 0;}\n")
        self.paths = {"project/project.json": self.project, "project/main.c": self.main,
                      "project/public/selected.h": self.header, "project/check.c": self.provider}
        self.target = "host"

    def resolved(self, project, platform_root, **overrides):
        target = overrides.get("target") or self.target
        descriptor = ROOT / "platform/targets" / (target + ".json")
        data = json.loads(descriptor.read_bytes())
        paths = self.paths.copy()
        sources = ["project/main.c", "project/check.c"]
        support = {}
        for reference in data.get("sources", ()):
            key = (descriptor.parent / reference).resolve().relative_to(ROOT).as_posix()
            sources.append("platform/" + key)
            paths["platform/" + key] = platform_root / key
        for role, reference in data.get("files", {}).items():
            key = (descriptor.parent / reference).resolve().relative_to(ROOT).as_posix()
            support[role] = "platform/" + key
            paths["platform/" + key] = platform_root / key
        plan = {"format": IR_FORMAT, "project_file": "project/project.json",
                "name": "app-test", "target": target, "board": data["board"], "test": data["test"],
                "profile": overrides.get("profile") or "host", "modules": ["app", "test.check"],
                "providers": {"test.check": "selected"}, "sources": sources,
                "build": {"backend": "gnu", "config": data["config"], "files": support},
                "headers": ["project/public/selected.h"], "include_dirs": ["project/public"],
                "inputs": {key: hashlib.sha256(path.read_bytes()).hexdigest() for key, path in paths.items()}}
        return plan, paths

    def invoke(self, command, *, locked=False, resolver=None, root=ROOT):
        args = argparse.Namespace(command=command, out_dir=self.out, locked=locked,
                                  target=None, profile=None)
        with patch.object(backend, "resolve", side_effect=resolver or self.resolved):
            backend.run(args, self.project, root)

    def test_selected_objects_run_and_archives_are_reproducible(self):
        (self.root / "alternative.c").write_text("#error unselected provider\n")
        self.invoke("configure")
        lock = (self.out / "platform.lock").read_bytes()
        self.invoke("test", locked=True)
        current = self.out / "current"
        self.assertEqual(subprocess.run([current / "app.elf"]).returncode, 0)
        self.assertIn("check", (current / "link.map").read_text())
        self.assertEqual(lock, (current / "platform.lock").read_bytes())
        self.invoke("package", locked=True)
        artifact = current / "app-test.zip"
        contents = artifact.read_bytes()
        self.assertTrue(inspect_output(self.out, None, ROOT, check_current=True)["test_current"])
        self.invoke("package", locked=True)
        self.assertEqual(contents, artifact.read_bytes())
        with zipfile.ZipFile(artifact) as archive:
            self.assertEqual(archive.read("app.elf"), (current / "app.elf").read_bytes())
            self.assertEqual(archive.read("test-result.json"), (current / "test-result.json").read_bytes())
            self.assertEqual(json.loads(archive.read("composition.json"))["modules"], ["app", "test.check"])
        self.out = self.root / "second output"
        with self.assertRaisesRegex(ValueError, "no successful current test"):
            self.invoke("package")
        self.invoke("test")
        self.invoke("package")
        self.assertEqual(contents, (self.out / "current/app-test.zip").read_bytes())

    def test_posix_system_headers_exported_through_symlinks_are_locked(self):
        self.provider.write_text("#include <errno.h>\nint check(void) { return EAGAIN == 0; }\n")
        self.invoke("configure")
        headers = json.loads((self.out / "platform.lock").read_bytes())["compiler_headers"]
        self.assertTrue(any(key.endswith("/errno.h") for key in headers))
        self.invoke("test", locked=True)

    def test_optional_header_decision_is_locked_without_an_include_dependency(self):
        optional = self.root / "optional-port.h"
        self.provider.write_text(f'#if __has_include("{optional}")\n#define PORT 23\n'
                                 '#else\n#define PORT 17\n#endif\nint check(void) {return PORT;}\n')
        self.invoke("build")
        previous = (self.out / "current").resolve()
        self.assertEqual(subprocess.run([previous / "app.elf"]).returncode, 17)
        optional.touch()
        with self.assertRaisesRegex(ValueError, "lock mismatch"):
            self.invoke("build", locked=True)
        self.assertEqual((self.out / "current").resolve(), previous)
        self.invoke("configure")
        self.invoke("build", locked=True)
        self.assertEqual(subprocess.run([self.out / "current/app.elf"]).returncode, 23)

    def test_stage_specific_driver_options_are_frozen(self):
        wrapper = self.root / "board-cc"
        defaults = self.root / "board-defaults"
        compiler = shlex.quote(shutil.which("gcc"))
        for phase, switch, expression in (
                ("obj/*.i", '"-f${gain}char"', "(char)-1 < 0 ? 17 : 23"),
                ("-Wl,-Map,image/link.map", '"-Wl,--defsym,reading=$gain"', "(int)(unsigned long)reading")):
            with self.subTest(phase=phase):
                self.out = self.root / ("compiler" if phase.startswith("obj") else "linker")
                first, second = ("signed-", "unsigned-") if phase.startswith("obj") else ("17", "23")
                wrapper.write_text(f"#!/bin/sh\nread -r gain < {shlex.quote(str(defaults))}\n"
                                   f'for word do case "$word" in {phase}) exec {compiler} {switch} "$@";; esac; done\n'
                                   f'exec {compiler} "$@"\n')
                wrapper.chmod(0o755)
                self.provider.write_text(f"extern char reading[]; int check(void) {{ return {expression}; }}\n")
                def board(*args, **kwargs):
                    plan, paths = self.resolved(*args, **kwargs)
                    plan["build"]["config"]["tools"]["gcc"] = wrapper.name
                    return plan, paths
                with patch.dict(os.environ, PATH=str(self.root) + os.pathsep + os.environ["PATH"]):
                    defaults.write_text(first + "\n")
                    self.invoke("build", resolver=board)
                    image = self.out / "current"
                    initial = image.resolve()
                    self.assertEqual(subprocess.run([image / "app.elf"]).returncode, 17)
                    defaults.write_text(second + "\n")
                    with self.assertRaisesRegex(ValueError, "lock mismatch"):
                        self.invoke("build", locked=True)
                    self.assertEqual(image.resolve(), initial)
                    self.invoke("configure", resolver=board)
                    self.invoke("build", locked=True)
                    self.assertEqual(subprocess.run([image / "app.elf"]).returncode, 23)

    def test_executor_must_supply_a_successful_observation(self):
        self.invoke("test")
        image = (self.out / "current").resolve()
        for report in (None, {}, {"level": "host"}, {"level": "model", "passed": True},
                       {"level": "host", "command": "test"}, {"level": "model", "passed": True, "samples": []},
                       {"level": "host", "passed": True, "executor": "probe", "observations": {"vectors": []}},
                       {"level": "model", "passed": True, "samples": float("nan")},
                       {"level": "host", "exit_code": 0},
                       {"level": "host", "passed": True, "vector_sha256": "1" * 64, "observations": []},
                       {"level": "host", "passed": True, "sample_count": 0, "observations": []},
                       {"level": "host", "passed": True, "observations": [{"case": "partial"}]},
                       {"level": "host", "passed": True, "target": "another-target", "samples": [7]},
                       {"level": "physical", "passed": True, "observations": [7]},
                       {"level": "host", "exit_code": 23}, {"level": "host", "exit_code": False},
                       {"level": "host", "exit_code": 0, "passed": False}):
            with self.subTest(report=report), patch("xplat_engine.verification.executors.host.execute", return_value=report):
                with self.assertRaisesRegex(ValueError, "executor"):
                    self.invoke("test", locked=True)
                self.assertEqual((self.out / "current").resolve(), image)
                self.assertFalse((self.out / ".xplat-tested-image.json").exists())

        validate_report({"level": "model", "passed": True, "observations": {"bytes": [0]}}, require_status=True)

    def test_executor_must_not_change_the_tested_payload(self):
        self.invoke("test")
        previously_tested = (self.out / "current").resolve()

        def changed(plan, image, platform_root, env):
            (image / "app.elf").write_bytes(b"changed after execution")
            return {"level": "host", "exit_code": 0, "observed": {"kind": "process-exit"}}

        with patch("xplat_engine.verification.executors.host.execute", side_effect=changed):
            with self.assertRaisesRegex(ValueError, "executor changed the tested image"):
                self.invoke("test", locked=True)
        self.assertEqual((self.out / "current").resolve(), previously_tested)

    def test_current_test_binds_project_attempt_and_live_inputs(self):
        self.invoke("test")
        proof = self.out / backend.TEST_PROOF
        saved = proof.read_bytes()
        cli = [sys.executable, ROOT / "xplat.py", "verify", "--out-dir", self.out.name, "--require-test"]

        def verify(*options):
            return subprocess.run([*cli, *options], cwd=self.root, capture_output=True, text=True)

        self.assertEqual(verify("--project", self.project).returncode, 0)
        copied = self.root / "copied-output"
        shutil.copytree(self.out, copied, symlinks=True)
        copied_command = [sys.executable, ROOT / "xplat.py", "verify", "--out-dir", copied]
        historical = subprocess.run(copied_command, capture_output=True, check=True)
        self.assertFalse(json.loads(historical.stdout)["test_current"])
        self.assertNotEqual(subprocess.run([*copied_command, "--require-test"], capture_output=True).returncode, 0)
        other = self.root / "other"
        other.mkdir()
        shutil.copyfile(self.project, other / self.project.name)
        self.assertNotEqual(verify("--project", other / self.project.name).returncode, 0)
        original = self.provider.read_bytes()
        self.provider.write_bytes(b"int check(void) { return 23; }")
        self.assertNotEqual(verify("--project", self.project).returncode, 0)
        self.assertNotEqual(verify().returncode, 0)
        offline = subprocess.run(cli[:-1], cwd=self.root, capture_output=True, check=True)
        self.assertTrue(json.loads(offline.stdout)["verified"])
        self.assertFalse(json.loads(offline.stdout)["test_current"])
        self.provider.write_bytes(original)

        execute = host.execute

        def missing_image(plan, image, root, env):
            (image / "app.elf").unlink()
            return execute(plan, image, root, env)

        with patch.object(host, "execute", side_effect=missing_image):
            with self.assertRaises(FileNotFoundError):
                self.invoke("test", locked=True)
        proof.write_bytes(saved)
        self.assertNotEqual(verify().returncode, 0)
        self.invoke("test", locked=True)
        self.assertEqual(verify().returncode, 0)
        proof.write_bytes(saved)
        self.assertNotEqual(verify().returncode, 0)

    def test_schema_change_before_running_revokes_previous_qualification(self):
        self.invoke("test")
        self.project.write_text('{"schema":1}')
        cli = [sys.executable, ROOT / "xplat.py"]
        args = ["--project", self.project, "--out-dir", self.out]
        self.assertNotEqual(subprocess.run([*cli, "test", *args], capture_output=True).returncode, 0)
        self.project.write_text("{}")
        self.assertNotEqual(subprocess.run([*cli, "verify", *args, "--require-test"],
                                           capture_output=True).returncode, 0)

    def test_host_signal_and_timeout_disqualify_superseded_observation(self):
        flag = self.root / "action"
        self.provider.write_text(
            "#include <signal.h>\n#include <stdio.h>\nint check(void) {\n"
            f' FILE *mode = fopen("{flag}", "r");\n'
            " if (!mode) return 0;\n"
            " const int action = fgetc(mode); fclose(mode);\n"
            " if (action == 's') raise(SIGTERM);\n"
            " if (action == 't') for (;;) {}\n"
            " if (action == 'r') return 23;\n"
            " return 31;\n}\n")
        def timed(project, root, **kwargs):
            plan, paths = self.resolved(project, root, **kwargs)
            plan["test"]["timeout_seconds"] = 1
            return plan, paths

        self.invoke("test", resolver=timed)
        current = (self.out / "current").resolve()
        cli = [sys.executable, ROOT / "xplat.py", "verify", "--out-dir", self.out, "--require-test"]
        self.assertEqual(subprocess.run(cli, capture_output=True).returncode, 0)
        for mode, error, status in (("e", subprocess.CalledProcessError, 31),
                                    ("r", subprocess.CalledProcessError, 23),
                                    ("s", subprocess.CalledProcessError, -signal.SIGTERM),
                                    ("t", subprocess.TimeoutExpired, None)):
            flag.write_text(mode)
            with self.subTest(mode=mode), self.assertRaises(error) as caught:
                self.invoke("test", locked=True)
            if status is not None:
                self.assertEqual(caught.exception.returncode, status)
            self.assertEqual((self.out / "current").resolve(), current)
            self.assertNotEqual(subprocess.run(cli, capture_output=True).returncode, 0)
        flag.unlink()
        self.invoke("test", locked=True)
        self.assertEqual(subprocess.run(cli, capture_output=True).returncode, 0)

    def test_staged_sources_have_reproducible_timestamps(self):
        self.provider.write_text('#include <string.h>\nint check(void) {'
                                 'return strcmp(__TIMESTAMP__, "Tue Jan  1 00:00:00 1980");}\n')
        self.invoke("test")

    def test_locked_edits_and_failed_build_leave_last_success(self):
        self.invoke("build")
        current = (self.out / "current").resolve()
        old_lock = (self.out / "platform.lock").read_bytes()
        self.header.write_text("int check(void); /* changed */\n")
        with self.assertRaisesRegex(ValueError, "lock"):
            self.invoke("build", locked=True)
        self.provider.write_text("int check(void) { return ; syntax error }\n")
        with self.assertRaisesRegex(ValueError, "configure"):
            self.invoke("build")
        self.assertEqual(old_lock, (self.out / "platform.lock").read_bytes())
        self.invoke("configure")
        configured = (self.out / "platform.lock").read_bytes()
        with self.assertRaises(subprocess.CalledProcessError):
            self.invoke("build")
        self.assertEqual(current, (self.out / "current").resolve())
        self.assertEqual(configured, (self.out / "platform.lock").read_bytes())
        self.provider.write_text("int check(void) { return 11; }\n")
        self.invoke("configure")
        with self.assertRaises(subprocess.CalledProcessError):
            self.invoke("test")
        self.assertEqual(current, (self.out / "current").resolve())

    def test_changed_input_or_unlisted_header_cannot_enter_build(self):
        def race(*args, **kwargs):
            resolved = self.resolved(*args, **kwargs)
            self.provider.write_text("int check(void) {return 7;}\n")
            return resolved

        with self.assertRaisesRegex(ValueError, "changed|digest"):
            self.invoke("build", resolver=race)
        hidden = self.root / "hidden.h"
        hidden.write_text("#define RET 0\n")
        for spelling in ("hidden.h", str(hidden)):
            self.provider.write_text(f'#include "{spelling}"\nint check(void) {{return RET;}}\n')
            with self.assertRaises((subprocess.CalledProcessError, ValueError)):
                self.invoke("build")
        self.assertFalse((self.out / "current").exists())

    def test_backend_cannot_change_the_frozen_plan(self):
        from xplat_engine.backends import gnu

        self.invoke("build")
        previous = (self.out / "current").resolve()
        lock = (self.out / "platform.lock").read_bytes()
        prepare = gnu.prepare

        def change_target(plan, *args):
            result = prepare(plan, *args)
            plan["target"] = "unexpected"
            return result

        with patch.object(gnu, "prepare", side_effect=change_target):
            with self.assertRaisesRegex(ValueError, "backend changed the frozen build IR"):
                self.invoke("configure")
        self.assertEqual((self.out / "current").resolve(), previous)
        self.assertEqual((self.out / "platform.lock").read_bytes(), lock)

    def test_concurrent_package_and_failed_execution_preserve_complete_generation(self):
        self.invoke("test")
        self.invoke("package")
        current = self.out / "current"
        previous = current.resolve()
        contents = (previous / "app-test.zip").read_bytes()
        self.provider.write_text("int check(void) {return 9;}\n")
        self.invoke("configure")
        settings = dict(out_dir=self.out, locked=True, target=None, profile=None)
        with patch.object(backend, "resolve", side_effect=self.resolved), ThreadPoolExecutor(max_workers=3) as pool:
            jobs = {command: pool.submit(backend.run, argparse.Namespace(command=command, **settings),
                                         self.project, ROOT)
                    for command in ("test", "package")}
            with self.assertRaises(subprocess.CalledProcessError):
                jobs["test"].result()
            with self.assertRaisesRegex(ValueError, "no successful current test"):
                jobs["package"].result()
        self.assertEqual(current.resolve(), previous)
        self.assertEqual((previous / "app-test.zip").read_bytes(), contents)
        self.assertFalse(inspect_output(self.out, None, ROOT, check_current=True)["test_current"])
        with zipfile.ZipFile(current / "app-test.zip") as archive:
            self.assertIsNone(archive.testzip())
            self.assertEqual(archive.read("app.elf"), (current / "app.elf").read_bytes())
            self.assertEqual(archive.read("platform.lock"), (previous / "platform.lock").read_bytes())

    def test_current_verification_checks_the_test_owners_live_sources(self):
        self.invoke("test")
        self.assertTrue(inspect_output(self.out, None, ROOT, check_current=True)["test_current"])
        current = (self.out / "current").resolve()
        self.provider.write_text("int check(void) {return 9;}\n")
        self.assertFalse(inspect_output(self.out, None, ROOT, check_current=True)["test_current"])
        self.assertEqual(inspect_bundle(current)["ir"]["name"], "app-test")
        with self.assertRaisesRegex(ValueError, "lock input digest changed"):
            self.invoke("package")
        self.assertEqual((self.out / "current").resolve(), current)

    def test_locked_build_rejects_changed_preprocessed_input(self):
        from xplat_engine.backends import gnu

        self.invoke("test")
        previous = (self.out / "current").resolve()
        build = gnu.build

        def changed_translation(plan, stage, *args):
            translated = stage / "obj/1.i"
            translated.write_bytes(translated.read_bytes().replace(b"return 0", b"return 9"))
            return build(plan, stage, *args)

        with patch.object(gnu, "build", side_effect=changed_translation):
            with self.assertRaisesRegex(ValueError, "GNU preprocessed input changed"):
                self.invoke("build", locked=True)
        self.assertEqual((self.out / "current").resolve(), previous)

    def test_test_rejects_live_input_change_during_execution(self):
        self.invoke("test")
        previous = (self.out / "current").resolve()
        execute = backend.execute_test

        def changed_source(*args):
            result = execute(*args)
            self.provider.write_text("int check(void) {return 9;}\n")
            return result

        with patch.object(backend, "execute_test", side_effect=changed_source):
            with self.assertRaisesRegex(ValueError, "lock input digest changed"):
                self.invoke("test", locked=True)
        self.assertEqual((self.out / "current").resolve(), previous)
        self.assertFalse(inspect_output(self.out, None, ROOT, check_current=True)["test_current"])

    def test_locked_build_consumes_frozen_ir_without_resolving_again(self):
        self.invoke("configure")
        def forbidden(*args, **kwargs):
            self.fail("a locked build must execute the frozen IR")
        self.invoke("build", locked=True, resolver=forbidden)
        self.invoke("build", resolver=forbidden)
        self.assertEqual((self.out / "build-ir.json").read_bytes(),
                         (self.out / "current/build-ir.json").read_bytes())
        self.assertEqual(inspect_bundle(self.out / "current")["ir"]["name"], "app-test")
        (self.out / "current/app.elf").write_bytes(b"changed image")
        with self.assertRaisesRegex(ValueError, "digest"):
            inspect_bundle(self.out / "current")

    def test_cli_rejects_truncated_composition_zip_without_traceback(self):
        self.invoke("test")
        self.invoke("package", locked=True)
        package = self.out / "current/app-test.zip"
        package.write_bytes(package.read_bytes()[:-20])
        result = subprocess.run([sys.executable, ROOT / "xplat.py", "verify", "--out-dir", self.out],
                                capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("ERROR: invalid composition ZIP", result.stderr)
        self.assertNotIn("Traceback", result.stderr)

    def test_backend_must_supply_an_image_payload(self):
        from xplat_engine.backends import gnu
        def metadata_only(plan, stage, prepared, tools, env):
            image = stage / "image"
            image.mkdir()
            (image / "platform.lock").write_text("placeholder")
            return image
        with patch.object(gnu, "build", metadata_only), patch.object(gnu, "inspect", return_value={}):
            with self.assertRaisesRegex(ValueError, "payload"):
                self.invoke("build")
        self.assertFalse((self.out / "current").exists())

    def test_postlink_heap_policy_catches_undeclared_allocations(self):
        self.provider.write_text("#include <stdlib.h>\nvoid *volatile keep;\n"
                                 "int check(void) { keep = malloc(8); return keep == 0; }\n")
        def constrained(*args, **kwargs):
            plan, paths = self.resolved(*args, **kwargs)
            return {**plan, "checks": ["no_heap"]}, paths
        with self.assertRaisesRegex(ValueError, "no_heap.*malloc"):
            self.invoke("build", resolver=constrained)
        self.assertFalse((self.out / "current").exists())

    def test_corrupt_ir_and_over_budget_do_not_publish(self):
        self.invoke("build")
        current = (self.out / "current").resolve()
        def constrained(*args, **kwargs):
            plan, paths = self.resolved(*args, **kwargs)
            return {**plan, "budget": {"static_ram_bytes": 0}}, paths
        self.invoke("configure", resolver=constrained)
        with self.assertRaisesRegex(ValueError, "static_ram_bytes"):
            self.invoke("build")
        self.assertEqual(current, (self.out / "current").resolve())
        (self.out / "build-ir.json").write_text("{}")
        with self.assertRaisesRegex(ValueError, "lock"):
            self.invoke("test", locked=True)

    def test_registered_cross_toolchains_link_declared_application(self):
        compilers = {"avr": os.getenv("AVR_CC", "avr-gcc"),
                     "g474-bare": os.getenv("CROSS", "arm-none-eabi-") + "gcc"}
        available = {target for target, cc in compilers.items() if shutil.which(cc)}
        if not available:
            self.skipTest("no registered cross compiler installed")
        for target in sorted(available):
            with self.subTest(target=target):
                self.target = target
                self.out = self.root / ("build-" + target)
                self.invoke("configure")
                self.invoke("build", locked=True)
                image = self.out / "current"
                elf = (image / "app.elf").read_bytes()
                self.assertEqual(elf[:4], b"\x7fELF")
                self.assertEqual(int.from_bytes(elf[18:20], "little"), 83 if target == "avr" else 40)
                if target == "avr":
                    self.assertTrue((image / "app.hex").read_bytes().startswith(b":"))
                    self.assertIn("crtatmega328p", (image / "link.map").read_text())
                else:
                    vector = (image / "app.bin").read_bytes()[:8]
                    self.assertEqual(int.from_bytes(vector[:4], "little"), 0x20004000)
                    self.assertGreaterEqual(int.from_bytes(vector[4:8], "little"), 0x08000001)
                    self.assertIn("Reset_Handler", (image / "link.map").read_text())

    def test_locked_checks_g474_startup_and_linker_before_preprocessing(self):
        if not shutil.which(os.getenv("CROSS", "arm-none-eabi-") + "gcc"):
            self.skipTest("no G474 cross compiler installed")
        self.target = "g474-bare"
        platform = self.root / "board-files"
        for name in ("platform/providers/bsp/stm32g474/src/startup.c", "platform/providers/bsp/stm32g474/linker/g474.ld"):
            dest = platform / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / name, dest)
        self.invoke("build", root=platform)
        current = (self.out / "current").resolve()
        for name in ("platform/providers/bsp/stm32g474/linker/g474.ld", "platform/providers/bsp/stm32g474/src/startup.c"):
            with self.subTest(name=name):
                path = platform / name
                original = path.read_bytes()
                path.write_bytes(b"#error stale board support\n")
                with self.assertRaisesRegex(ValueError, "lock"):
                    self.invoke("build", locked=True, root=platform)
                path.write_bytes(original)
                self.assertEqual(current, (self.out / "current").resolve())

    def test_cross_test_requires_an_executor(self):
        self.target = "avr"
        with self.assertRaisesRegex(ValueError, "executor"):
            self.invoke("test")
        self.assertFalse((self.out / "current").exists())


if __name__ == "__main__":
    unittest.main()
