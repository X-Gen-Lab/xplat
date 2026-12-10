"""Real 8051 object, image and instruction-model checks when the tools exist."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from xplat_engine.backends import sdcc
from xplat_engine.executors import ucsim

ROOT = Path(__file__).resolve().parents[1]
SDCC = shutil.which("sdcc")
SIM = shutil.which("ucsim_51") or shutil.which("s51")


class TargetLayoutTests(unittest.TestCase):
    def test_memory_ranges_are_required_and_bounded(self):
        config = {"model": "small", "memory": {"code": "flash", "iram": "iram", "xram": "xram"}}
        regions = {"flash": {"space": "code", "origin": 0, "size": 8192},
                   "iram": {"space": "idata", "origin": 0, "size": 256},
                   "xram": {"space": "xdata", "origin": 0, "size": 256}}
        plan = {"build": {"config": config}, "hardware": {"memory": regions}}
        self.assertIn("--code-size", sdcc.layout_flags(plan))
        regions["iram"]["size"] = 257
        with self.assertRaisesRegex(ValueError, "iram"):
            sdcc.layout_flags(plan)
        del regions["iram"]
        with self.assertRaisesRegex(ValueError, "iram"):
            sdcc.layout_flags(plan)

    def test_wrong_symbol_and_memory_type_are_rejected(self):
        text = "D:   00000001  _status        app\nC:   000000A0  _halt  app\n"
        self.assertEqual(ucsim.symbol(text, "C", "halt"), 0xA0)
        with self.assertRaisesRegex(ValueError, "status"):
            ucsim.symbol(text, "C", "status")
        with self.assertRaisesRegex(ValueError, "halt"):
            ucsim.symbol(text + text, "C", "halt")


    def test_malformed_model_probe_exits_before_running_an_image(self):
        with tempfile.TemporaryDirectory() as work:
            fixture = Path(work)
            with self.assertRaisesRegex(ValueError, "probe symbol"):
                ucsim.run_case({"id": "invalid"}, {}, "", {}, None, fixture, {})
            (fixture / "vectors.json").write_text(json.dumps({
                "schema": 1, "cases": [{"id": "one", "write": {}, "expect": []}] * 2}))
            with self.assertRaisesRegex(ValueError, "duplicate"):
                ucsim.replay_cases({"files": {"vectors": "vectors.json"}}, fixture)
            with self.assertRaisesRegex(ValueError, "missing 8051 instruction executor"):
                ucsim.execute({"test": {"cpu": "C52"}}, fixture, ROOT, {"PATH": work})


class ConsumerTests(unittest.TestCase):
    def invoke(self, project, out, action, *args, success=True):
        run = subprocess.run([sys.executable, ROOT / "xplat.py", action, "--project", project,
                              "--out-dir", out, *args], text=True, capture_output=True)
        self.assertEqual(run.returncode == 0, success, run.stdout + run.stderr)
        return run

    def test_abi_failure_precedes_tool_detection(self):
        with tempfile.TemporaryDirectory() as work:
            project = Path(work) / "consumer"
            shutil.copytree(ROOT / "examples/8051", project)
            manifest = project / "component.json"
            value = json.loads(manifest.read_text())
            value["abi"]["c_byte_bits"] = 16
            manifest.write_text(json.dumps(value))
            refused = self.invoke(project / "project.json", Path(work) / "out", "configure", success=False)
            self.assertIn("example.rom.check", refused.stderr)
            self.assertIn("c_byte_bits", refused.stderr)

    @unittest.skipUnless(SDCC, "requires SDCC to compare manifest and compiler ABIs")
    def test_external_target_cannot_advertise_unsupported_compiler_features(self):
        with tempfile.TemporaryDirectory() as work:
            project = Path(work) / "consumer"
            shutil.copytree(ROOT / "examples/8051", project)
            path = project / "project.json"
            config = json.loads(path.read_bytes())
            config["target"] = "external-mcs51"
            config["target_manifests"] = ["target.json"]
            config["tests"][config["target"]] = config["tests"].pop("at89s52")
            path.write_text(json.dumps(config))
            target = json.loads((ROOT / "hardware/targets/at89s52.json").read_bytes())
            target["id"] = config["target"]
            module_path = project / "component.json"
            module = json.loads(module_path.read_bytes())
            for section, key, value in (("abi", "generic_pointer_bits", 32),
                                        ("abi", "endianness", "big"),
                                        ("abi", "code_pointer_bits", 8),
                                        ("abi", "float_abi", "hardware"),
                                        ("config", "float_abi", "hardware")):
                with self.subTest(section=section, key=key):
                    declared = dict(target, **{section: dict(target[section], **{key: value})})
                    (project / "target.json").write_text(json.dumps(declared))
                    requirements = dict(module["abi"])
                    if section == "abi":
                        requirements[key] = value
                    module_path.write_text(json.dumps(dict(module, abi=requirements)))
                    dest = Path(work) / "out"
                    failure = self.invoke(path, dest, "configure", success=False)
                    self.assertIn(key, failure.stderr)
                    self.assertIn("SDCC", failure.stderr)
                    self.assertFalse((dest / "platform.lock").exists())
                    self.assertFalse((dest / "current").exists())

    @unittest.skipUnless(SDCC and SIM, "requires SDCC and uCsim's 8052 instruction engine")
    def test_replay_relocation_and_last_good_image(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            project = root / "independent project"
            shutil.copytree(ROOT / "examples/8051", project)
            config, first = project / "project.json", root / "first"
            self.invoke(config, first, "configure")
            self.invoke(config, first, "build", "--locked")
            self.invoke(config, first, "simulate", "--locked")
            expected = {"standard": 165, "empty": 165, "binary": 165, "bad-check": 90, "length-exceeded": 225}
            trace = json.loads((first / "current/test-result.json").read_bytes())
            self.assertEqual(trace["level"], "model")
            self.assertEqual({case["id"]: case["observations"]["xp_test_status"] for case in trace["cases"]}, expected)
            image = first / "current"
            usage = json.loads((image / "resources.json").read_bytes())
            self.assertEqual(usage["xdata_bytes"], 20)
            self.assertEqual(usage["static_ram_bytes"], usage["iram_bytes"] + usage["xdata_bytes"])
            self.assertGreater(usage["flash_bytes"], 0)
            self.assertLessEqual(usage["flash_bytes"], 8192)
            saved = image.resolve()
            second_project = root / "relocated"
            shutil.copytree(project, second_project)
            second = root / "second"
            self.invoke(second_project / "project.json", second, "configure")
            self.invoke(second_project / "project.json", second, "test", "--locked")
            for entry in ("app.ihx", "memory.mem", "link.map", "test-result.json", "resources.json", "platform.lock"):
                self.assertEqual((image / entry).read_bytes(), (second / "current" / entry).read_bytes(), entry)
            vectors = project / "vectors.json"
            altered = json.loads(vectors.read_bytes())
            altered["cases"][0]["expect"][0]["value"] = 99
            vectors.write_text(json.dumps(altered))
            refused = self.invoke(config, first, "simulate", "--locked", success=False)
            self.assertIn("vectors.json", refused.stderr)
            self.invoke(config, first, "configure")
            observed = self.invoke(config, first, "test", "--locked", success=False)
            self.assertIn("xp_test_status was 0xa5, expected 0x63", observed.stderr)
            self.assertEqual(image.resolve(), saved)

    @unittest.skipUnless(SDCC, "requires SDCC to inspect linked allocator definitions")
    def test_linked_allocator_obeys_nano_policy(self):
        with tempfile.TemporaryDirectory() as work:
            project = Path(work) / "consumer"
            shutil.copytree(ROOT / "examples/8051", project)
            source = project / "check.c"
            code = source.read_text().replace('#include "xp_mcs51_rom.h"',
                '#include <stdlib.h>\n#include "xp_mcs51_rom.h"\n'
                '__xdata char __sdcc_heap[48];\nconst unsigned int __sdcc_heap_size = 48;')
            code = code.replace("    xp_test_ready();",
                "    xp_test_ready();\n    if (malloc(xp_packet[0])) { xp_test_status = 2; }")
            source.write_text(code)
            config = project / "project.json"
            output = Path(work) / "out"
            self.invoke(config, output, "build", "--profile", "tiny")
            usage = json.loads((output / "current/resources.json").read_bytes())
            self.assertIn("_malloc", usage["heap_symbols"])
            prior = (output / "current").resolve()
            self.invoke(config, output, "configure", "--profile", "nano")
            denied = self.invoke(config, output, "build", "--profile", "nano", "--locked", success=False)
            self.assertIn("no_heap", denied.stderr)
            self.assertIn("_malloc", denied.stderr)
            self.assertEqual((output / "current").resolve(), prior)
