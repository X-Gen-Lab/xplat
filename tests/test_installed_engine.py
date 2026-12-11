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


ROOT = Path(__file__).resolve().parents[1]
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
                self.assertIn("host/src/xplat_engine/_platform/platform/profiles/nano.json", pkg.namelist())
                self.assertEqual({name for name in pkg.namelist() if "/evidence/" in name},
                                 {"host/src/xplat_engine/_platform/engineering/records/esp32s3/tools.json"})
                self.assertIn("host/src/xplat_engine/_platform/tests/vectors/link-v1.json", pkg.namelist())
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
            self.assertIn("platform/platform/providers/checksum/nibble/crc16.c", selected["sources"])
            registry = json.loads(run([cli, "hardware", "list"]))
            self.assertIn("avr", {row["id"] for row in registry["targets"]})
            self.assertIn("g474-bare", run([cli, "target", "list"]))
            for folder, target in (("zephyr", "zephyr-native"), ("esp32s3", "esp32s3-idf")):
                project = work / "installed-consumer" / folder
                shutil.copytree(ROOT / "examples/native" / folder, project)
                native = json.loads(run([cli, "resolve"], project))
                self.assertEqual(native["target"], target)
                self.assertEqual(native["build"]["backend"], "native")
                self.assertTrue(native["sources"])
            run([cli, "init", "historic", "--template", "host"])
            self.assertEqual(json.loads((work / "historic/project.json").read_text())["schema"], 1)
            run([cli, "init", "consumer"])
            self.assertEqual(json.loads((work / "consumer/project.json").read_text())["schema"], 2)
            consumer = work / "consumer"
            ir = json.loads(run([cli, "resolve"], consumer))
            self.assertEqual(ir["format"], "xplat-build-ir-v1")
            chosen = json.loads(run([cli, "component", "list"], consumer))
            self.assertEqual([row["id"] for row in chosen], ir["modules"])
            self.assertEqual(ir, json.loads(run([sys.executable, ROOT / "xplat.py", "resolve"], consumer)))
            run([cli, "configure"], consumer)
            run([cli, "test", "--locked"], consumer)
            memory = json.loads(run([cli, "inspect", "--memory"], consumer))
            self.assertGreater(memory["static_ram_bytes"], 0)
            self.assertTrue(json.loads(run([cli, "verify"], consumer))["verified"])
