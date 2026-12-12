"""A project-defined target joins static composition through public manifests."""
from importlib.util import find_spec
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from xplat_engine.resolver import resolve
from xplat_engine.resolver import effective_abi

ROOT = Path(__file__).resolve().parents[2]


def write(path, content):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(content) if not isinstance(content, str) else content)


class ProductFixture(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.sdk = self.root / "sdk"
        self.product = self.root / "external project"
        self.path = self.product / "project.json"
        self.module = dict(schema=2, kind="component", id="recorder", version="1.0.0",
                           sources=["reading.c"], headers=["include/weather/status.h"],
                           include_dirs=["include"], abi={"address_spaces": ["data"]},
                           dependencies=[], requires={}, provides={}, uses=[])
        self.target = dict(schema=1, kind="target", id="ambient-lab", board="sensor-v2", revision="r2",
                           domain="posix", image="app", backend="gnu", config={}, test={"executor":"host"},
                           abi={"c_byte_bits": 8, "address_spaces": ["data", "code"]})
        self.project = dict(schema=2, name="acquisition", target="ambient-lab", profile="host",
                            application="recorder", manifests=["recorder/component.json"], providers={},
                            target_manifests=["boards/lab.json"])
        write(self.path, self.project)
        write(self.product / "boards/lab.json", self.target)
        write(self.product / "recorder/component.json", self.module)
        write(self.product / "recorder/reading.c",
              '#include "weather/status.h"\nint main(void) { return TEMP_OK != 1; }\n')
        write(self.product / "recorder/include/weather/status.h", "#define TEMP_OK 1\n")
        write(self.sdk / "platform/profiles/host.json", {"schema": 1, "id":"host", "allows":[]})


class EngineIRTests(ProductFixture):
    def test_fixture_inputs_validate_symbol_address_space_and_buffer_size(self):
        manifest = self.product / self.project["manifests"][0]
        for declaration, message in (
                ([], "fixture_inputs must name firmware buffers"),
                ({"invalid-symbol": {"space": "xdata", "bytes": 8}}, "invalid XDATA fixture input invalid-symbol"),
                ({"capture": {"space": "idata", "bytes": 8}}, "invalid XDATA fixture input capture"),
                ({"capture": {"space": "xdata", "bytes": True}}, "invalid XDATA fixture input capture"),
                ({"capture": {"space": "xdata", "bytes": 0}}, "invalid XDATA fixture input capture"),
                ({"capture": {"space": "xdata", "bytes": 65537}}, "invalid XDATA fixture input capture")):
            with self.subTest(declaration=declaration):
                write(manifest, dict(self.module, fixture_inputs=declaration))
                with self.assertRaisesRegex(ValueError, message):
                    resolve(self.path, self.sdk)
        for size in (1, 65536):
            with self.subTest(size=size):
                write(manifest, dict(self.module, fixture_inputs={"capture": {"space": "xdata", "bytes": size}}))
                plan, _ = resolve(self.path, self.sdk)
                self.assertIn("project/recorder/component.json", plan["inputs"])

    def test_provider_claims_require_hardware_and_own_their_identity(self):
        self.module["requires"] = {"sample": 1}
        write(self.product / "recorder/component.json", self.module)
        self.project["manifests"].append("meter.json")
        write(self.path, self.project)
        provider = dict(schema=2, kind="provider", id="wire", version="1.0.0", sources=[],
                        headers=[], dependencies=[], uses=[], requires={}, provides={"sample": 1})
        for updates, message in [
                ({"hardware_claims": 5}, "must be a list"),
                ({"kind": "component", "hardware_claims": [{"resource": "gpio.TEST"}]}, "need a hardware package"),
                ({"hardware_claims": [{"resource": "gpio.TEST", "owner": "other"}]}, "unknown.*owner"),
                ({"hardware_claims": [{"resource": "gpio.TEST"}]}, "resource claims need a hardware package")]:
            with self.subTest(updates=updates):
                write(self.product / "meter.json", dict(provider, **updates))
                with self.assertRaisesRegex(ValueError, message):
                    resolve(self.path, self.sdk)

    def test_external_target_and_namespaced_headers_reach_the_ir(self):
        plan, paths = resolve(self.path, self.sdk)
        self.assertEqual(plan["format"], "xplat-build-ir-v2")
        self.assertEqual(plan["target"], "ambient-lab")
        self.assertEqual(plan["build"]["backend"], "gnu")
        self.assertEqual((plan["board"], plan["domain"], plan["image"]), ("sensor-v2", "posix", "app"))
        self.assertEqual(plan["include_dirs"], ["project/recorder/include"])
        self.assertEqual(plan["module_graph"], {"recorder": []})
        self.assertEqual(set(paths), set(plan["inputs"]))
        self.assertIn("project/boards/lab.json", plan["inputs"])
        self.assertNotIn(str(self.root), json.dumps(plan))
        cli = subprocess.run([sys.executable, ROOT / "xplat.py", "resolve", "--project", self.path],
                             text=True, capture_output=True)
        self.assertEqual(cli.returncode, 0, cli.stderr)
        self.assertEqual(json.loads(cli.stdout)["target"], "ambient-lab")

    def test_nan_and_yaml_dates_cannot_enter_a_lock(self):
        from xplat_engine.model.manifest import read_document
        for literal in ("NaN", "Infinity", "1e999", "-1e999"):
            with self.subTest(literal=literal):
                write(self.product / "numeric.json", '{"ratio":' + literal + '}')
                with self.assertRaisesRegex(ValueError, "non-finite"):
                    read_document(self.product / "numeric.json")
        write(self.product / "numeric.json", '{"ratio":1.25e3}')
        self.assertEqual(read_document(self.product / "numeric.json"), {"ratio": 1250})
        if find_spec("yaml") is None:
            return
        write(self.product / "numeric.yaml", "timestamp: 2026-12-10\n")
        with self.assertRaisesRegex(ValueError, "JSON-compatible"):
            read_document(self.product / "numeric.yaml")

    def test_abi_mismatch_rejected_before_compilation(self):
        self.module["abi"] = {"address_spaces":["xdata"]}
        write(self.product / "recorder/component.json", self.module)
        with self.assertRaisesRegex(ValueError, "recorder.*address_spaces.*xdata"):
            resolve(self.path, self.sdk)

    def test_duplicate_target_rejected(self):
        write(self.sdk / "platform/targets/ambient-lab.json", self.target)
        with self.assertRaisesRegex(ValueError, "duplicate.*ambient-lab"):
            resolve(self.path, self.sdk)

    def test_namespace_exports_allow_distinct_status_headers_and_reject_alias(self):
        other = dict(self.module, id="bus", sources=[], headers=["pub/bus/status.h"], include_dirs=["pub"])
        write(self.product / "bus/component.json", other)
        write(self.product / "bus/pub/bus/status.h", "#define BUS_OK 0\n")
        self.module["dependencies"]=["bus"]
        write(self.product / "recorder/component.json", self.module)
        self.project["manifests"].append("bus/component.json")
        write(self.path, self.project)
        plan, _ = resolve(self.path, self.sdk)
        self.assertEqual(set(plan["include_dirs"]), {"project/bus/pub", "project/recorder/include"})
        other["headers"]=["pub/weather/status.h"]
        write(self.product / "bus/component.json", other)
        write(self.product / "bus/pub/weather/status.h", "#define OTHER 2\n")
        with self.assertRaisesRegex(ValueError, "weather/status.h.*collides"):
            resolve(self.path, self.sdk)


class TargetValidationTests(ProductFixture):
    """Mutations use a real consumer and target file with explicit contract edges."""

    def test_compiler_may_refine_byte_order_on_a_compiler_defined_architecture(self):
        core = {"capabilities": {"atomic_8": True}}
        for order in ("little", "big"):
            hw = {"architecture":{"endianness":"compiler-defined","address_spaces":["xdata","code"]}, "core":core}
            expected = effective_abi({"endianness":order,"model":"small","atomic_8":True}, hw, "sdcc")
            self.assertEqual(expected["endianness"], order)
            self.assertEqual(expected["model"], "small")
        hw = {"architecture":{"address_spaces":["code","xdata"]}, "core":core}
        self.assertEqual(effective_abi({"address_spaces":["code"]}, hw, "small")["address_spaces"], ["code"])
        hw = {"architecture":{"endianness":"big"}, "core":core}
        with self.assertRaisesRegex(ValueError, "endianness.*disagrees"):
            effective_abi({"endianness":"little"}, hw, "sdcc")

    def test_contract_major_parameters_are_validated_at_the_owner(self):
        module_path = self.product / "recorder/component.json"
        for requirement, message in [
                ([], "aliases"), ({"therm": {}}, "must declare"), ({"therm": {"contract": 3}}, "must declare"),
                ({"therm": {"contract": "device.uart@0"}}, "contract major"),
                ({"therm": {"contract": "device.uart@v1"}}, "contract major"),
                ({"bad name": {"contract": "device.uart@1"}}, "identifier")]:
            with self.subTest(requirement=requirement):
                write(module_path, dict(self.module, device_requires=requirement))
                with self.assertRaisesRegex(ValueError, message):
                    resolve(self.path, self.sdk)
        write(module_path, dict(self.module, requires={"device.uart": 2},
                                device_requires={"therm": {"contract": "device.uart@1"}}))
        with self.assertRaisesRegex(ValueError, "recorder.*conflicting contract majors"):
            resolve(self.path, self.sdk)
        # The dependency is reached through device_requires alone.
        provider = dict(self.module, id="uart.driver", kind="provider", sources=[], headers=[],
                        include_dirs=[], provides={"device.uart": 1})
        write(self.product / "uart.json", provider)
        self.project["manifests"].append("uart.json")
        write(self.path, self.project)
        write(module_path, dict(self.module, device_requires={"therm": {"contract": "device.uart@1"}}))
        with self.assertRaisesRegex(ValueError, "hardware package"):
            resolve(self.path, self.sdk)

    def test_target_default_pin_selects_one_abi_and_product_pin_wins(self):
        self.module["requires"] = {"measure": 1}
        self.target["providers"] = {"measure": "narrow", "unused": "optional"}
        for name, abi in (("narrow", {"c_byte_bits": 8}), ("wide", {"c_byte_bits": 16})):
            write(self.product / (name + ".json"),
                  dict(self.module, id=name, kind="provider", sources=[], headers=[], include_dirs=[],
                       abi=abi, requires={}, provides={"measure": 1}))
            self.project["manifests"].append(name + ".json")
        write(self.product / "boards/lab.json", self.target)
        write(self.product / "recorder/component.json", self.module)
        write(self.path, self.project)
        ir, _ = resolve(self.path, self.sdk)
        self.assertEqual(ir["providers"], {"measure": "narrow"})
        self.project["providers"] = {"measure": "wide"}
        write(self.path, self.project)
        with self.assertRaisesRegex(ValueError, "wide.*c_byte_bits.*16"):
            resolve(self.path, self.sdk)
        self.target["providers"] = {}
        self.project["providers"] = {}
        write(self.product / "boards/lab.json", self.target)
        write(self.path, self.project)
        self.assertEqual(resolve(self.path, self.sdk)[0]["providers"], {"measure": "narrow"})

    def test_locks_board_support_test_inputs_and_tightest_budget(self):
        self.target.update(budget={"static_ram_bytes": 1024, "flash_bytes": 5000},
                           files={"linker":"memory.ld"}, sources=["boot.c"], headers=["boot.h"],
                           test={"executor":"chip", "files":{"board":"model.json"}})
        for name in ("memory.ld", "model.json", "boot.c", "boot.h"):
            write(self.product / "boards" / name, "/* fixture */")
        write(self.product / "boards/lab.json", self.target)
        self.project["budget"] = {"static_ram_bytes": 900}
        write(self.path, self.project)
        write(self.sdk / "platform/profiles/host.json", {"schema":1, "id":"host","allows":[],
                                                  "budget":{"flash_bytes":4096}})
        plan, _ = resolve(self.path, self.sdk)
        self.assertEqual(plan["budget"], {"static_ram_bytes":900, "flash_bytes":4096})
        self.assertEqual(plan["build"]["files"]["linker"], "project/boards/memory.ld")
        self.assertIn("project/boards/boot.c", plan["sources"])
        self.assertIn("project/boards/boot.h", plan["headers"])
        self.assertIn("project/boards/model.json", plan["inputs"])
        self.project["tests"] = {"ambient-lab": {"executor":"benchmodel", "files":{"expected":"vectors.yaml"}}}
        write(self.product / "vectors.yaml", "result: 42\n")
        write(self.path, self.project)
        changed, _ = resolve(self.path, self.sdk)
        self.assertEqual(changed["test"]["files"], {"expected": "project/vectors.yaml"})
        self.assertNotIn("project/boards/model.json", changed["inputs"])

    def test_invalid_metadata_rejects_before_emitting_ir(self):
        for changes, message in [
            ({"name":"BAD"}, "project name"), ({"profile":"none"}, "profile"), ({"target":"lost"}, "target"),
            ({"providers":[]}, "map capabilities"), ({"tests":[]}, "map target"),
            ({"tests":{"ghost":{"executor":"x"}}}, "target"),
            ({"tests":{"ambient-lab":{}}}, "executor"),
            ({"tests":{"ambient-lab":{"executor":"./cmd"}}}, "executor"),
            ({"tests":{"ambient-lab":{"executor":None,"files":[]}}}, "test files"),
            ({"budget":{"stack_bytes":4}}, "budget"), ({"budget":{"flash_bytes":True}}, "integer"),
            ({"budget":{"static_ram_bytes":-1}}, "integer"), ({"budget":[]}, "budget"),
            ({"manifests":[]}, "application")]:
            with self.subTest(changes=changes):
                write(self.path, dict(self.project, **changes))
                with self.assertRaisesRegex(ValueError, message):
                    resolve(self.path, self.sdk)
        write(self.path, self.project)
        for changes, message in [
            ({"kind":"board"}, "kind target"), ({"abi":[]}, "abi must"),
            ({"abi":{"x":{}}}, "invalid ABI"), ({"archives":True}, "archives must"),
            ({"hardware":True}, "hardware must"), ({"config":[]}, "config must"),
            ({"files":[]}, "must be an object"), ({"files":{"linker":5}}, "file reference"),
            ({"provides":{}}, "unknown"), ({"test":{"executor":False}}, "executor"),
            ({"files":{"linker":"absent.ld"}}, "missing regular file")]:
            with self.subTest(changes=changes):
                write(self.product / "boards/lab.json", dict(self.target, **changes))
                with self.assertRaisesRegex(ValueError, message):
                    resolve(self.path, self.sdk)
        write(self.product / "boards/lab.json", self.target)
        for changes, message in [
            ({"kind":"recipe"}, "expected kind"), ({"version":"1.0.0-alpha"}, "stable"),
            ({"include_dirs":["ghost"]}, "missing include directory"),
            ({"include_dirs":["include/weather"], "headers":["private.h"]}, "falls outside"),
            ({"requires":[]}, "capability"), ({"uses":["repeated","repeated"]}, "duplicate"),
            ({"headers":["reading.c"]}, "expected .h"), ({"sources":[""]}, "nonempty")]:
            with self.subTest(changes=changes):
                write(self.product / "recorder/private.h", "/* private */")
                write(self.product / "recorder/component.json", dict(self.module, **changes))
                with self.assertRaisesRegex(ValueError, message):
                    resolve(self.path, self.sdk)

    def test_duplicate_manifest_references_between_target_and_product_share_one_definition(self):
        self.target["manifests"] = ["../recorder/component.json"]
        write(self.product / "boards/lab.json", self.target)
        plan, _ = resolve(self.path, self.sdk)
        self.assertEqual(plan["modules"], ["recorder"])
        write(self.sdk / "platform/profiles/host.json", {"schema":1,"id":"other","allows":[]})
        with self.assertRaisesRegex(ValueError, "expected profile id host"):
            resolve(self.path, self.sdk)
