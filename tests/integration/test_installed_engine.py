"""Run the wheel in a fresh environment and compare its frozen build with the checkout."""
import importlib.util
import json
import os
import shutil
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import venv
import zipfile


ROOT = Path(__file__).resolve().parents[2]
HAVE_BUILD_TOOLS = all(importlib.util.find_spec(name) for name in ("pip", "setuptools", "wheel"))


@unittest.skipUnless(HAVE_BUILD_TOOLS, "wheel packaging requires pip, setuptools and wheel")
class InstalledEngineTests(unittest.TestCase):
    def test_clean_install_executes_from_outside_checkout(self):
        with tempfile.TemporaryDirectory(prefix="xplat wheel ") as work:
            work = Path(work)
            env = {key: value for key, value in os.environ.items() if key not in {"XPLAT_ROOT", "PYTHONPATH"}}
            env.update(SOURCE_DATE_EPOCH="315532800", PIP_DISABLE_PIP_VERSION_CHECK="1", PIP_NO_INDEX="1")

            def run(args, cwd=work):
                done = subprocess.run(args, cwd=cwd, env=env, text=True, capture_output=True)
                self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
                return done.stdout

            run([sys.executable, "-m", "pip", "wheel", "--no-build-isolation", "--no-deps", "-w", work, ROOT])
            wheel, = work.glob("*.whl")
            with zipfile.ZipFile(wheel) as pkg:
                self.assertIn("xplat_engine/_platform/platform/profiles/nano.json", pkg.namelist())
                self.assertFalse(any("/engineering/" in name for name in pkg.namelist()))
                self.assertIn("xplat_engine/_platform/tests/vectors/link-v1.json", pkg.namelist())
            destination = work / "env"
            venv.EnvBuilder(with_pip=False).create(destination)
            run([sys.executable, "-m", "pip", "--python", destination / "bin/python",
                 "install", "--no-deps", wheel])
            cli = destination / "bin/xplat"
            for verb in ("configure", "build", "test", "package"):
                empty_out = work / "no-project-output"
                missing = subprocess.run([cli, verb, "--out-dir", empty_out], cwd=work, env=env,
                                         text=True, capture_output=True)
                self.assertNotEqual(missing.returncode, 0, verb)
                self.assertIn("no project manifest", missing.stderr)
                self.assertFalse(empty_out.exists())
            entries = json.loads(run([cli, "component", "list"]))
            selected = next(item for item in entries if item["id"] == "crc.nibble")
            self.assertIn("platform/platform/providers/service/checksum/nibble/src/crc16.c", selected["sources"])
            registry = json.loads(run([cli, "hardware", "list"]))
            self.assertIn("avr", {row["id"] for row in registry["targets"]})
            self.assertIn("g474-bare", run([cli, "target", "list"]))
            for folder, target in (("zephyr", "zephyr-native"), ("esp32s3", "esp32s3-idf")):
                project = work / "installed-consumer" / folder
                shutil.copytree(ROOT / "examples/native" / folder, project)
                native = json.loads(run([cli, "resolve"], project))
                self.assertEqual(native["target"], target)
                self.assertEqual(native["build"]["backend"], "native")
                self.assertEqual(native["owner"], "native-owned")
                self.assertTrue(native["sources"])
            run([cli, "init", "sensor", "--template", "esp-idf"])
            sensor = work / "sensor"
            self.assertTrue((sensor / "main/frame.cpp").is_file())
            for target in ("esp32c3-idf", "esp32s3-idf55", "esp32p4-idf"):
                native = json.loads(run([cli, "resolve", "--target", target], sensor))
                self.assertEqual(native["target"], target)
                self.assertIn("project/main/frame.cpp", native["sources"])
            run([cli, "init", "hello", "--template", "host"])
            self.assertEqual(json.loads((work / "hello/project.json").read_text())["schema"], 2)
            run([cli, "init", "consumer"])
            self.assertEqual(json.loads((work / "consumer/project.json").read_text())["schema"], 2)
            consumer = work / "consumer"
            ir = json.loads(run([cli, "resolve"], consumer))
            self.assertEqual(ir["format"], "xplat-build-ir-v2")
            chosen = json.loads(run([cli, "component", "list"], consumer))
            self.assertEqual([row["id"] for row in chosen], ir["modules"])
            self.assertEqual(ir, json.loads(run([sys.executable, ROOT / "xplat.py", "resolve"], consumer)))
            run([cli, "configure"], consumer)
            run([cli, "test", "--locked"], consumer)
            memory = json.loads(run([cli, "inspect", "--memory"], consumer))
            self.assertGreater(memory["static_ram_bytes"], 0)
            self.assertTrue(json.loads(run([cli, "verify"], consumer))["verified"])

            # Independent data relocation must still work when the bundled
            # catalog is absent, without losing the installed engine identity.
            bundled, = destination.glob("lib/python*/site-packages/xplat_engine/_platform")
            external = work / "external"
            bundled.rename(external)
            env["XPLAT_ROOT"] = str(external)
            version = external / "VERSION"
            original = version.read_bytes()
            self.assertIn("g474-bare", run([cli, "target", "list"]))
            for wrong in (b"999.0.0\n", None):
                if wrong is None:
                    version.unlink()
                else:
                    version.write_bytes(wrong)
                for args in (["target", "list"], ["init", "incompatible", "--template", "host"]):
                    bad = subprocess.run([cli, *args], cwd=work, env=env, text=True, capture_output=True)
                    self.assertNotEqual(bad.returncode, 0)
                    self.assertIn("VERSION", bad.stderr)
                    self.assertNotIn("Traceback", bad.stderr)
                    self.assertFalse((work / "incompatible").exists())
            version.write_bytes(original)
            run([cli, "init", "restored", "--template", "host"])
