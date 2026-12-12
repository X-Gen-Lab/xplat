"""Exercise descriptor and installed backend discovery from a genuine consumer project."""
import hashlib
from importlib.metadata import PathDistribution
from importlib.util import find_spec
import json
import os
from pathlib import Path
import py_compile
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from xplat_engine.plugins.identity import dependency_identities
from xplat_engine.plugins.inputs import direct_origin_matches


ROOT = Path(__file__).resolve().parents[2]
CLI = ROOT / "xplat.py"


class RegisteredBackendTests(unittest.TestCase):
    @unittest.skipUnless(find_spec("packaging"), "requires the Python plugin dependency extra")
    def test_python_plugin_requires_its_imported_wheel_even_when_preloaded(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name, source in (
                    ("calibration_data", "GAIN = 23\n"),
                    ("board_backend", "def read():\n    import calibration_data\n    return calibration_data.GAIN\n")):
                (root / (name + ".py")).write_text(source)
                info = root / (name + "-1.0.dist-info")
                info.mkdir()
                (info / "METADATA").write_text(f"Metadata-Version: 2.1\nName: {name}\nVersion: 1.0\n")
                (info / "RECORD").write_text(f"{name}.py,,\n{info.name}/METADATA,,\n")
            entry = root / "board_backend-1.0.dist-info"
            (entry / "entry_points.txt").write_text("[xplat.backends]\nboard-input = board_backend\n")
            with (entry / "RECORD").open("a") as record:
                record.write(f"{entry.name}/entry_points.txt,,\n")
            env = dict(os.environ, PYTHONPATH=os.pathsep.join([str(ROOT / "host/src"), str(root)]))
            command = ("from xplat_engine.plugins.discovery import select_plugin\n"
                       "backend, identity = select_plugin('backends', 'board-input', 'xplat_engine.backends', ())\n"
                       "print(backend.read(), sorted(identity.get('dependencies', {})))\n")

            for preload in ("", "import calibration_data\n"):
                with self.subTest(preloaded=bool(preload)):
                    failed = subprocess.run([sys.executable, "-c", preload + command], cwd=root,
                                            env=env, text=True, capture_output=True)
                    self.assertNotEqual(failed.returncode, 0)
                    self.assertIn("undeclared plugin Python dependency: calibration_data", failed.stderr)

            metadata = entry / "METADATA"
            metadata.write_text(metadata.read_text() + "Requires-Dist: calibration-data==1.0\n")
            passed = subprocess.run([sys.executable, "-c", command], cwd=root, env=env, text=True, capture_output=True)
            self.assertEqual(passed.returncode, 0, passed.stderr)
            self.assertEqual(passed.stdout.strip(), "23 ['calibration-data']")

    def test_direct_url_checks_archive_hash_revision_and_source_subdirectory(self):
        archive = {"url": "file:///wheels/driver.whl", "archive_info": {"hashes": {"sha256": "abcdef"}}}
        self.assertTrue(direct_origin_matches("file:///wheels/driver.whl#sha256=abcDEF", archive))
        self.assertFalse(direct_origin_matches("file:///wheels/driver.whl#sha256=bbcdef", archive))
        self.assertFalse(direct_origin_matches("file:///else/driver.whl#sha256=abcdef", archive))
        vcs = {"url": "https://example.org/firmware.git", "subdirectory": "driver",
               "vcs_info": {"vcs": "git", "requested_revision": "v1", "commit_id": "a" * 40}}
        self.assertTrue(direct_origin_matches("git+https://example.org/firmware.git@v1#subdirectory=driver", vcs))
        self.assertFalse(direct_origin_matches("git+https://example.org/firmware.git@v2#subdirectory=driver", vcs))
        self.assertFalse(direct_origin_matches("git+https://example.org/firmware.git@v1", vcs))

    @unittest.skipUnless(find_spec("packaging"), "the plugins extra is required to parse dependency markers")
    def test_plugin_dependencies_include_transitive_extras_and_file_changes(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            def install(name, requirements=()):
                info = root / (name + "-1.0.dist-info")
                info.mkdir()
                (info / "METADATA").write_text(f"Metadata-Version: 2.1\nName: {name}\nVersion: 1.0\n" +
                                               "".join(f"Requires-Dist: {r}\n" for r in requirements))
                (info / "RECORD").write_text(f"{name}.py,,\n{info.name}/METADATA,,\n")
                (root / (name + ".py")).write_text("VALUE = 1\n")
                return PathDistribution(info)
            packages = {"backend": install("backend", ["driver[calibration]>=1"]),
                        "driver": install("driver", ['gain; extra == "calibration"', 'absent; extra == "unused"']),
                        "gain": install("gain", ["backend"])}
            with patch("xplat_engine.plugins.identity.metadata.distribution", side_effect=packages.__getitem__):
                first = dependency_identities(packages["backend"], [])
                self.assertEqual(set(first), {"driver", "gain"})
                (root / "gain.py").write_text("VALUE = 2\n")
                second = dependency_identities(packages["backend"], [])
                self.assertNotEqual(first["gain"]["sha256"], second["gain"]["sha256"])
                self.assertEqual(first["driver"], second["driver"])

    def command(self, folder, *args, env=None, ok=True):
        proc = subprocess.run([sys.executable, CLI, *args], cwd=folder, env=env,
                              capture_output=True, text=True)
        self.assertEqual(proc.returncode == 0, ok, proc.stderr + proc.stdout)
        return proc

    def test_external_target_and_installed_plugin_without_core_changes(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            project = root / "external"
            self.command(root, "init", project, "--template", "component")
            installed = root / "installed"
            package = installed / "weather_backend.py"
            metadata = installed / "weather_backend-1.0.dist-info"
            metadata.mkdir(parents=True)
            package.write_text("from xplat_engine.backends.gnu import probe, prepare, build\n"
                               "from xplat_engine.backends.gnu import inspect as gnu_inspect\n"
                               "def inspect(plan, image, tools, env):\n"
                               "    return dict(gnu_inspect(plan, image, tools, env), probe='outside-sdk')\n")
            (metadata / "METADATA").write_text("Metadata-Version: 2.1\nName: weather-backend\nVersion: 1.0\n")
            (metadata / "entry_points.txt").write_text("[xplat.backends]\nweather-test = weather_backend\n")
            installer = metadata / "direct_url.json"
            installer.write_text(json.dumps({"url": (root / "first.whl").as_uri()}))
            record = metadata / "RECORD"
            record.write_text("weather_backend.py,,\nweather_backend-1.0.dist-info/METADATA,,\n"
                              "weather_backend-1.0.dist-info/entry_points.txt,,\n"
                              "weather_backend-1.0.dist-info/direct_url.json,,\n"
                              "weather_backend-1.0.dist-info/RECORD,,\n")
            env = dict(os.environ, PYTHONPATH=str(installed))
            target = json.loads((ROOT / "platform/targets/host.json").read_bytes())
            target.update(id="desktop-lab", board="desk-v1", backend="weather-test")
            (project / "target.json").write_text(json.dumps(target))
            path = project / "project.json"
            manifest = json.loads(path.read_bytes())
            manifest.update(target="desktop-lab", target_manifests=["target.json"])
            path.write_text(json.dumps(manifest))
            self.command(project, "configure", env=env)
            self.command(project, "test", "--locked", env=env)
            self.command(project, "package", "--locked", env=env)
            image = project / "build/desktop-lab/current"
            ir = json.loads((image / "build-ir.json").read_bytes())
            self.assertEqual(ir["board"], "desk-v1")
            self.assertEqual(ir["build"]["backend"], "weather-test")
            self.assertIn("project/target.json", ir["inputs"])
            self.assertEqual(json.loads((image / "resources.json").read_bytes())["probe"], "outside-sdk")
            shadow = root / "workshop"
            shadow.mkdir()
            (shadow / package.name).write_text("raise RuntimeError('unregistered calibration module')\n")
            shadow_env = dict(env, PYTHONPATH=os.pathsep.join((str(shadow), str(installed))))
            rejected = self.command(project, "build", "--locked", env=shadow_env, ok=False)
            self.assertIn("plugin import path mismatch", rejected.stderr)
            self.assertEqual(json.loads((image / "resources.json").read_bytes())["probe"], "outside-sdk")
            # Explicit timestamp caches can still match the size/mtime of a different source.
            stamp = package.stat()
            py_compile.compile(str(package), doraise=True, invalidation_mode=py_compile.PycInvalidationMode.TIMESTAMP)
            package.write_text(package.read_text().replace("outside-sdk", "outside-new"))
            os.utime(package, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
            self.command(project, "configure", env=env)
            self.command(project, "build", "--locked", env=env)
            self.assertEqual(json.loads((image / "resources.json").read_bytes())["probe"], "outside-new")
            # pip writes the source wheel path and new RECORD even for identical wheel bytes.
            installer.write_text(json.dumps({"url": (root / "elsewhere/second.whl").as_uri()}))
            record.write_text(record.read_text().replace("direct_url.json,,", "direct_url.json,,17"))
            self.command(project, "build", "--locked", env=env)
            # A changed plugin helper invalidates the existing frozen configuration.
            old_sha = hashlib.sha256((image / "app.elf").read_bytes()).digest()
            package.write_text(package.read_text() + "\n# rebuilt independently\n")
            result = self.command(project, "build", "--locked", env=env, ok=False)
            self.assertIn("lock mismatch: plugins", result.stderr)
            self.assertEqual(old_sha, hashlib.sha256((image / "app.elf").read_bytes()).digest())

    def test_avr_resource_budget_uses_copy_down_data_load_and_run_addresses(self):
        if not shutil.which(os.environ.get("AVR_CC", "avr-gcc")):
            self.skipTest("AVR GNU toolchain not installed")
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            self.command(root, "init", root / "sensor", "--template", "component")
            project = root / "sensor"
            config = project / "project.json"
            product = json.loads(config.read_bytes())
            product.update(target="avr", profile="tiny")
            product["providers"]["checksum.crc16"] = "crc.nibble"
            config.write_text(json.dumps(product))
            self.command(project, "build")
            image = project / "build/avr/current"
            data = json.loads((image / "resources.json").read_bytes())
            sections = {entry["name"]: entry for entry in data["sections"]}
            self.assertGreaterEqual(sections[".data"]["size"], 32)
            self.assertEqual(data["flash_bytes"], sections[".text"]["size"] + sections[".data"]["size"])
            self.assertEqual(data["static_ram_bytes"], sections[".data"]["size"] + sections[".bss"]["size"])
            prior = image.resolve()
            product["budget"] = {"flash_bytes": data["flash_bytes"] - 1}
            config.write_text(json.dumps(product))
            self.command(project, "configure")
            error = self.command(project, "build", ok=False)
            self.assertIn("flash_bytes", error.stderr)
            self.assertEqual(image.resolve(), prior)

    def test_g474_flash_budget_counts_linker_alignment_holes(self):
        if not shutil.which(os.getenv("CROSS", "arm-none-eabi-") + "gcc"):
            self.skipTest("Arm GNU toolchain not installed")
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            project = root / "padded"
            self.command(root, "init", project, "--template", "component")
            target = json.loads((ROOT / "platform/targets/g474-bare.json").read_bytes())
            target.update(id="padded-g474", sources=["@xplat/platform/providers/bsp/stm32g474/src/startup.c"], files={"linker": "memory.ld"})
            (project / "target.json").write_text(json.dumps(target))
            script = (ROOT / "platform/providers/bsp/stm32g474/linker/g474.ld").read_text().replace(".text : {", ".text ALIGN(2048) : {")
            (project / "memory.ld").write_text(script)
            config = project / "project.json"
            product = json.loads(config.read_bytes())
            product.update(target="padded-g474", target_manifests=["target.json"])
            config.write_text(json.dumps(product))
            self.command(project, "build")
            image = project / "build/padded-g474/current"
            usage = json.loads((image / "resources.json").read_bytes())
            self.assertLess(usage["load_bytes"], 2048)
            self.assertGreater(usage["flash_bytes"], 2048)
            self.assertEqual(usage["flash_bytes"], (image / "app.bin").stat().st_size)
            product["budget"] = {"flash_bytes": usage["load_bytes"]}
            config.write_text(json.dumps(product))
            self.command(project, "configure")
            refused = self.command(project, "build", ok=False)
            self.assertIn("flash_bytes", refused.stderr)
