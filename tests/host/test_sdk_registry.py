"""Exercise the public SDK registry and its refusal paths from outside the checkout."""
import json
import runpy
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from xplat_engine.model.native_sdk import RELEASES, registration
from xplat_engine.workspace.native_sdk import check_python_dependencies, idf_tools, python_licenses


ROOT = Path(__file__).resolve().parents[2]


class SdkRegistryTests(unittest.TestCase):
    def setUp(self):
        parent = tempfile.TemporaryDirectory()
        self.addCleanup(parent.cleanup)
        self.work = Path(parent.name)
        self.home = self.work / "registry"
        self.env = dict(os.environ, XPLAT_SDK_HOME=str(self.home))

    def invoke(self, *args, success=True):
        result = subprocess.run([sys.executable, ROOT / "xplat.py", *args], cwd=self.work, env=self.env,
                                text=True, capture_output=True)
        self.assertEqual(result.returncode == 0, success, result.stderr)
        self.assertNotIn("Traceback", result.stderr)
        return result

    def test_catalog_lists_exact_pins_and_missing_install_never_falls_back(self):
        items = json.loads(self.invoke("sdk", "list").stdout)
        releases = {item["name"]: item for item in items}
        native = {"esp-idf@5.4.2", "esp-idf@5.5.6", "zephyr@4.2.0", "zephyr-stm32@4.2.0"}
        cubes = {"stm32cube-g4@1.6.3", "stm32cube-f1@1.8.7", "stm32cube-g0@1.6.3",
                 "stm32cube-f4@1.29.0", "stm32cube-h7@1.13.1", "stm32cube-u5@1.9.0"}
        self.assertEqual(set(RELEASES), native)
        self.assertEqual(set(releases), native | cubes)
        for name in cubes:
            self.assertEqual(releases[name]["adapter"], "source")
            packages = releases[name]["components"]
            self.assertEqual(set(packages), {"core", "device", "hal"})
            self.assertEqual(packages["device"]["depends"], ["core"])
            self.assertEqual(packages["hal"]["depends"], ["device"])
            self.assertEqual(packages["hal"]["license"]["spdx"], "BSD-3-Clause")
        self.assertFalse(any(item["installed"] for item in items))
        for name, target in (("esp-idf@5.4.2", "esp32s3-idf"), ("zephyr@4.2.0", "zephyr-native"),
                             ("zephyr-stm32@4.2.0", "g474-zephyr")):
            config = json.loads((ROOT / "platform/targets" / (target + ".json")).read_text())["config"]
            self.assertEqual(releases[name]["commit"], config["sdk_commit"])
            error = self.invoke("doctor", "--target", target, success=False)
            self.assertIn("missing registered", error.stderr)
        self.assertFalse(self.home.exists())

    def test_failed_copy_does_not_register_and_unknown_versions_are_rejected(self):
        release = "esp-idf@5.5.6"
        source = self.work / "broken"
        (source / "venv/bin").mkdir(parents=True)
        (source / "venv/bin/python").touch()
        failed = self.invoke("sdk", "install", release, "--from", source, success=False)
        self.assertIn("checkout or virtual environment", failed.stderr)
        self.assertFalse(list(self.home.glob("esp-idf*")))
        self.assertTrue((source / "venv/bin/python").exists())
        self.invoke("sdk", "install", "esp-idf@latest", "--from", source, success=False)

    def test_corrupt_registration_is_refused_by_inspect_and_consumer(self):
        self.home.mkdir()
        record = self.home / "esp-idf@5.4.2.json"
        record.write_text(json.dumps(dict(schema=1, root=str(self.work), identity={}, sha256="0" * 64)))
        for args in (("sdk", "inspect", "esp-idf@5.4.2"), ("doctor", "--target", "esp32s3-idf")):
            self.assertIn("digest or release changed", self.invoke(*args, success=False).stderr)

    def test_catalog_rejects_broken_records_and_location_drift_before_running_tools(self):
        self.home.mkdir()
        name = "esp-idf@5.4.2"
        record = self.home / (name + ".json")

        def entry():
            return next(row for row in json.loads(self.invoke("sdk", "list").stdout) if row["name"] == name)

        record.write_text("[]")
        self.assertEqual(entry()["status"], "invalid")
        self.assertFalse(entry()["installed"])
        source = self.work / "runtime"
        (source / "esp-idf-v5.4.2").mkdir(parents=True)
        (source / "venv/bin").mkdir(parents=True)
        for tool in ("cmake", "ninja", "python"):
            (source / "venv/bin" / tool).touch()
        identity = {"release": RELEASES[name], "toolchains": {"esp32s3": "a" * 64}}
        initial = registration(source, identity)
        record.write_text(json.dumps(initial))
        self.assertTrue(entry()["installed"])
        moved = registration(self.work, identity)
        self.assertEqual(initial["sha256"], moved["sha256"])
        self.assertNotEqual(initial["location_sha256"], moved["location_sha256"])
        record.write_text(json.dumps(dict(initial, root=str(self.work))))
        self.assertIn("location changed", entry()["error"])
        self.assertIn("location changed", self.invoke("sdk", "inspect", name, success=False).stderr)
        self.assertIn("location changed", self.invoke("doctor", "--target", "esp32s3-idf", success=False).stderr)

    def test_missing_cache_stops_before_extracting_the_runtime(self):
        runtime = self.work / "runtime"
        result = subprocess.run([sys.executable, ROOT / "engineering/ci/ci/prepare-idf55.py", "restore",
                                 "--cache", self.work / "cache", "--runtime", runtime],
                                cwd=self.work, text=True, capture_output=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("missing or changed offline SDK input", result.stderr)
        self.assertFalse(runtime.exists())


    def test_native_recovery_needs_exact_pins_before_creating_runtime(self):
        cache = self.work / "offline"
        cache.mkdir()
        runtime = self.work / "runtime"
        cli = ROOT / "engineering/ci/ci/prepare-idf55.py"
        for name in RELEASES:
            if "sha256" in RELEASES[name]:
                (cache / Path(RELEASES[name]["source"]).name).write_bytes(b"incomplete SDK archive")
            with self.subTest(name=name):
                result = subprocess.run([sys.executable, "-I", cli, "restore", "--sdk", name, "--cache", cache,
                                         "--runtime", runtime], cwd=self.work, text=True, capture_output=True)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("missing or changed offline SDK input", result.stderr)
                self.assertFalse(runtime.exists())

    def test_interrupted_restore_releases_only_the_new_destination(self):
        runtime = self.work / "fresh"
        restore = runpy.run_path(str(ROOT / "engineering/ci/ci/prepare-idf55.py"))["restore"]
        with patch("platform.system", return_value="Linux"), patch("platform.machine", return_value="x86_64"), \
                patch("sys.version_info", (3, 12)), patch("subprocess.run", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                restore(self.work, runtime, self.work / "sdk.zip", None, {})
            self.assertFalse(runtime.exists())
            runtime.mkdir()
            marker = runtime / "existing"
            marker.touch()
            with self.assertRaises(FileExistsError):
                restore(self.work, runtime, self.work / "sdk.zip", None, {})
            self.assertTrue(marker.is_file())

    def test_dependency_checks_use_a_private_home_and_propagate_failure(self):
        # An offline worker can have a numeric UID with no passwd entry.
        homes = []

        def run(command, *, check, env, stdout):
            self.assertTrue(check)
            self.assertEqual(stdout, subprocess.DEVNULL)
            home = Path(env["HOME"])
            self.assertTrue(home.is_absolute() and home.is_dir())
            self.assertNotEqual(home, self.home)
            self.assertEqual(env["PIP_CONFIG_FILE"], os.devnull)
            self.assertEqual(env["PIP_NO_INDEX"], "1")
            homes.append(home)
            if command[-2:] == ["pip", "check"]:
                raise subprocess.CalledProcessError(1, command)

        clean = {"PIP_NO_INDEX": "1"}
        with patch.dict(os.environ, HOME=str(self.home)), \
                patch("xplat_engine.workspace.native_sdk.subprocess.run", side_effect=run) as probe:
            with self.assertRaises(subprocess.CalledProcessError):
                check_python_dependencies(Path("python"), clean, self.work, self.work / "constraints.txt")
        self.assertEqual(probe.call_count, 2)
        self.assertEqual(homes[0], homes[1])
        self.assertFalse(homes[0].exists())
        self.assertEqual(clean, {"PIP_NO_INDEX": "1"})

    def test_license_declarations_match_the_observed_python_inventory(self):
        dist = self.work / "example-1.0.dist-info"
        dist.mkdir()
        (dist / "METADATA").write_text(
            "Name: example\nVersion: 1.0\nLicense-Expression: MIT\nLicense-File: LICENSE\n"
            "Classifier: License :: OSI Approved :: MIT License\n")
        with patch("xplat_engine.workspace.native_sdk.python_layout", return_value=([str(self.work)], None, None)):
            records = python_licenses(None, {}, [{"distribution": "example", "version": "1.0"}])
            self.assertEqual(records[0]["expression"], "MIT")
            self.assertEqual(records[0]["files"], ["LICENSE"])
            self.assertEqual(records[0]["classifiers"], ["License :: OSI Approved :: MIT License"])
            with self.assertRaisesRegex(ValueError, "changed while reading licenses"):
                python_licenses(None, {}, [])

    def test_installed_auxiliary_tools_reject_version_drift_and_identify_rom_bytes(self):
        tools = self.work / "tools"
        tools.mkdir()
        qemu = self.work / "qemu-xtensa"
        (qemu / "bin").mkdir(parents=True)
        binary = qemu / "bin/qemu-system-xtensa"
        binary.write_text("#!/bin/sh\necho test-release\n")
        binary.chmod(0o755)
        rom = qemu / "esp32s3_rev0_rom.bin"
        rom.write_bytes(b"release-1")
        package = {"name": "test-release", "status": "recommended", "linux-amd64": {"sha256": "a" * 64}}
        definition = dict(name=qemu.name, license="GPL-2.0-only", versions=[package],
                          version_cmd=[binary.name, "--version"], version_regex="(test-release)")
        (tools / "tools.json").write_text(json.dumps({"tools": [definition]}))
        before = idf_tools(self.work, self.work, os.environ)[qemu.name]
        rom.write_bytes(b"release-2")
        after = idf_tools(self.work, self.work, os.environ)[qemu.name]
        self.assertEqual(before["program"], after["program"])
        self.assertNotEqual(before["roms"], after["roms"])
        binary.write_text("#!/bin/sh\necho old-release\n")
        with self.assertRaisesRegex(ValueError, "differs from SDK recommendation"):
            idf_tools(self.work, self.work, os.environ)
