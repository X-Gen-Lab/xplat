"""Real 8051 object, image and instruction-model checks when the tools exist."""
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from xplat_engine.backends import sdcc
from xplat_engine.infrastructure.toolchain import build_env
from xplat_engine.verification.executors import ucsim

ROOT = Path(__file__).resolve().parents[2]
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

    def test_intel_hex_refuses_incomplete_overlapping_or_corrupt_images(self):
        data, eof = ":0100020007F6", ":00000001FF"
        with tempfile.TemporaryDirectory() as tmp:
            image = Path(tmp) / "image.ihx"
            image.write_text(data + "\n" + eof)
            self.assertEqual(sdcc.ihex_image(image), {2: 7})
            for rows, error in (([data], "incomplete"), ([data, data, eof], "overlapping"),
                                ([data[:-1] + "7", eof], "checksum"), ([eof, data], "framing")):
                with self.subTest(rows=rows):
                    image.write_text("\n".join(rows))
                    with self.assertRaisesRegex(ValueError, error):
                        sdcc.ihex_image(image)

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
                ucsim.case_commands({"id": "invalid"}, {}, "", {})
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
            target = json.loads((ROOT / "platform/targets/at89s52.json").read_bytes())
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
    def test_linker_must_only_search_the_staged_runtime_libraries(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            project, out = root / "consumer", root / "out"
            shutil.copytree(ROOT / "examples/8051", project)
            library = root / "runtime"
            library.mkdir()
            standard = next(path / "mcs51.lib" for path in sdcc.search_paths(SDCC, build_env())["libdir"]
                            if (path / "mcs51.lib").is_file())
            shutil.copyfile(standard, library / standard.name)
            wrapper = root / "sdcc"
            enable = root / "use-local-runtime"
            wrapper.write_text(f'#!/bin/sh\nif [ -f {shlex.quote(str(enable))} ]; then\n'
                               '  for arg do case "$arg" in --nostdlib) '
                               f'exec {shlex.quote(SDCC)} --lib-path {shlex.quote(str(library))} "$@";; esac; done\n'
                               f'fi\nexec {shlex.quote(SDCC)} "$@"\n')
            wrapper.chmod(0o755)
            path = str(root) + os.pathsep + os.environ["PATH"]
            with patch.dict(os.environ, PATH=path):
                self.invoke(project / "project.json", out, "build")
                previous = (out / "current").resolve()
                enable.touch()
                refused = self.invoke(project / "project.json", out, "build", "--locked", success=False)
                self.assertIn("undeclared object or library inputs", refused.stderr)
                self.assertEqual((out / "current").resolve(), previous)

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

    @unittest.skipUnless(SDCC, "requires the SDCC linker map, relocatable objects and final Intel HEX")
    def test_absolute_and_paged_storage_in_their_own_address_spaces(self):
        code = """const __code __at(0x0400) unsigned char lookup[] = {7, 9};
volatile __xdata __at(0x0040) unsigned char absolute[3] = {11, 12};
volatile __pdata unsigned char paged[7];
volatile __idata __at(0x0080) unsigned char upper[2] = {13, 14};
void main(void) { paged[0] = lookup[0]; absolute[1] = upper[1]; }
"""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            project, out = root / "consumer", root / "out"
            shutil.copytree(ROOT / "examples/8051", project)
            source, config = project / "check.c", project / "project.json"
            manifest = json.loads(config.read_bytes())
            source.write_text(code)
            self.invoke(config, out, "build")
            saved = (out / "current").resolve()
            report = json.loads((saved / "resources.json").read_bytes())
            self.assertEqual(report["flash_bytes"], 0x402)
            self.assertLess(report["flash_load_bytes"], report["flash_bytes"])
            self.assertEqual(report["xdata_bytes"], 3)
            self.assertEqual(report["pdata_bytes"], 7)
            self.assertEqual(report["xram_extent_bytes"], 0x43)
            self.assertEqual(report["static_ram_bytes"], report["iram_bytes"] + 0x43)
            self.assertEqual(report["xram_padding_bytes"], 0x43 - 10)
            self.assertTrue(any(row["space"] == "idata" and row["address"] == 0x80 and
                                row["size"] == 2 for row in report["sections"]))
            self.assertIsNone(report["stack_peak_bytes"])
            self.assertGreater(report["stack_available_bytes"], 0)
            for old, new, expected in (
                ("0x0400", "0x3000", r"SDCC .* outside flash"),
                ("0x0040", "0x0240", r"SDCC .* outside external_ram"),
                ("void main", "volatile __xdata __at(0x0041) unsigned char collision[2] = {15};\nvoid main",
                 "overlapping SDCC allocations"),
                (" = {11, 12}", "", "allocation size unresolved"),
            ):
                with self.subTest(change=new):
                    source.write_text(code.replace(old, new))
                    self.invoke(config, out, "configure")
                    failure = self.invoke(config, out, "build", "--locked", success=False)
                    self.assertRegex(failure.stderr, expected)
                    self.assertEqual((out / "current").resolve(), saved)
            source.write_text(code)
            for field in ("static_ram_bytes", "flash_bytes"):
                with self.subTest(field=field):
                    config.write_text(json.dumps(dict(manifest, budget={field: report[field] - 1})))
                    self.invoke(config, out, "configure")
                    failure = self.invoke(config, out, "build", "--locked", success=False)
                    self.assertIn(f"measured {report[field]} bytes exceeds budget", failure.stderr)
                    self.assertEqual((out / "current").resolve(), saved)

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
