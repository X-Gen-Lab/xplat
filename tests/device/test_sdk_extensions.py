"""Consumer-owned device type, deterministic binding inputs and target execution."""
import copy
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from xplat_engine.verification.executors.stream_vectors import posix_capture, steps_for
from xplat_engine.verification.executors.link_avr import compile_probe
from xplat_engine.resolver import resolve


ROOT = Path(__file__).resolve().parents[2]
PIN_EXAMPLE = ROOT / "examples/hardware/pin-output"


class ExternalDeviceTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.consumer = self.root / "consumer"
        shutil.copytree(PIN_EXAMPLE, self.consumer)
        self.project = self.consumer / "project.json"

    def test_new_type_resolves_and_generates_external_provider_calls(self):
        plan, _ = resolve(self.project, ROOT)
        generated = plan["generated"]["generated/xp_devices.c"]
        self.assertIn('const portb_binding xp_device_power = {1UL, 9UL, 0UL, 0UL}', generated)
        self.assertIn('const portb_binding xp_device_status = {5UL, 13UL, 0UL, 1UL}', generated)
        self.assertIn("portb_output_init(&xp_device_power)", generated)
        self.assertEqual(plan["initialization"], ["power", "status"])
        self.assertEqual(plan["resource_assignments"]["gpio.PB1"]["owner"], "power")
        self.assertNotIn("uart", generated)
        self.assertIn("uart.USART0", plan["hardware"]["soc"]["peripherals"])
        self.assertEqual(plan["hardware"]["extensions"], {"portb-outputs": "project/outputs.json"})
        self.assertIn("platform/platform/hardware/socs/atmega328p.json", plan["inputs"])
        self.assertIn("project/outputs.json", plan["inputs"])

    def test_refuses_malformed_and_unconsumed_static_inputs(self):
        provider = self.consumer / "portb/provider.json"
        original = json.loads(provider.read_bytes())
        for field, invalid, error in [
                ("type", "void", "C identifier"), ("init", "call(x)", "C identifier"),
                ("header", "../portb.h", "declared provider header"), ("header", "unknown.h", "declared provider header"),
                ("fields", ["selector", "selector"], "unique"), ("fields", ["code()"], "unknown static field"),
                ("fields", ["selector", "param.initial_high"], "routed pins"),
                ("fields", ["pin.out", "param.initial_high", "pin.extra"], "routed pins")]:
            with self.subTest(field=field, invalid=invalid):
                manifest = copy.deepcopy(original)
                manifest["device_bindings"]["device.digital-output@1"][field] = invalid
                provider.write_text(json.dumps(manifest))
                with self.assertRaisesRegex(ValueError, error):
                    resolve(self.project, ROOT)
        for field, value, error in [("kind", "component", "only providers"), ("provides", {}, "undeclared")]:
            with self.subTest(field=field, value=value):
                provider.write_text(json.dumps({**original, field: value}))
                with self.assertRaisesRegex(ValueError, error):
                    resolve(self.project, ROOT)

    def test_numeric_limits_and_missing_product_parameter(self):
        soc_path = self.consumer / "outputs.json"
        soc = json.loads(soc_path.read_bytes())
        product = json.loads(self.project.read_bytes())
        for bad in [-1, 2**32, "low"]:
            with self.subTest(value=bad):
                soc["peripherals"]["output.PB5"]["parameters"]["initial_high"] = {"values": [bad]}
                product["hardware"]["devices"]["status"]["params"] = {"initial_high": bad}
                soc_path.write_text(json.dumps(soc))
                self.project.write_text(json.dumps(product))
                with self.assertRaisesRegex(ValueError, "unsigned 32-bit"):
                    resolve(self.project, ROOT)
        product["hardware"]["devices"]["status"]["params"] = {}
        self.project.write_text(json.dumps(product))
        with self.assertRaisesRegex(ValueError, "incomplete device"):
            resolve(self.project, ROOT)

    @unittest.skipUnless(shutil.which("avr-gcc") and
                         (Path(os.environ.get("XPLAT_SIMAVR_PREFIX", "/usr")) / "include/simavr/sim_avr.h").is_file(),
                         "requires avr-gcc and libsimavr-dev")
    def test_avr_elf_changes_two_portb_pins_and_rejects_stale_lock(self):
        probe = self.root / "probe"
        compile_probe(self.consumer / "probe.c", probe, os.environ)
        cmd = [sys.executable, str(ROOT / "xplat.py")]
        elf = self.consumer / "build/avr/current/app.elf"
        previous = None
        for high in [True, False]:
            project = json.loads(self.project.read_bytes())
            project["hardware"]["devices"]["status"]["params"]["initial_high"] = high
            project["tests"]["avr"]["value"] = 34 if high else 2
            self.project.write_text(json.dumps(project))
            if previous is not None:
                result = subprocess.run([*cmd, "build", "--locked"], cwd=self.consumer, capture_output=True, text=True)
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(elf.read_bytes(), previous)
            subprocess.run([*cmd, "configure"], cwd=self.consumer, check=True, capture_output=True)
            subprocess.run([*cmd, "test", "--locked"], cwd=self.consumer, check=True, capture_output=True)
            evidence = json.loads((elf.parent / "test-result.json").read_bytes())
            self.assertEqual(evidence["observed"], {"port": "B", "ddr": 34, "value": 34 if high else 2})
            image = elf.read_bytes()
            self.assertNotEqual(previous, image)
            observation = subprocess.check_output([probe, elf, "B"], text=True, timeout=10)
            self.assertIn("DDRB=22 PORTB=" + ("22" if high else "02"), observation)
            extension = self.consumer / "outputs.json"
            baseline = extension.read_bytes()
            extension.write_bytes(baseline + b"\n")
            refusal = subprocess.run([*cmd, "build", "--locked"], cwd=self.consumer, capture_output=True, text=True)
            self.assertNotEqual(refusal.returncode, 0)
            self.assertIn("outputs.json", refusal.stderr)
            self.assertEqual(elf.read_bytes(), image)
            extension.write_bytes(baseline)
            previous = image

    def test_binding_header_cannot_be_shadowed_by_another_module(self):
        application = self.consumer / "app/component.json"
        module = json.loads(application.read_bytes())
        module["headers"].append("portb.h")
        application.write_text(json.dumps(module))
        (self.consumer / "app/portb.h").write_text("/* consumer-owned different ABI */\n")
        with self.assertRaisesRegex(ValueError, "header export portb.h collides"):
            resolve(self.project, ROOT)


    def test_nested_public_header_uses_its_export_name(self):
        provider = self.consumer / "portb/provider.json"
        public = self.consumer / "portb/include/product/portb.h"
        public.parent.mkdir(parents=True)
        (self.consumer / "portb/portb.h").rename(public)
        source = self.consumer / "portb/portb.c"
        source.write_text(source.read_text().replace('"portb.h"', '"product/portb.h"'))
        data = json.loads(provider.read_bytes())
        data.update(headers=["include/product/portb.h"], include_dirs=["include"])
        provider.write_text(json.dumps(data))
        with self.assertRaisesRegex(ValueError, "declared provider header export"):
            resolve(self.project, ROOT)
        data["device_bindings"]["device.digital-output@1"]["header"] = "product/portb.h"
        provider.write_text(json.dumps(data))
        ir, _ = resolve(self.project, ROOT)
        self.assertIn('#include "product/portb.h"', ir["generated"]["generated/xp_devices.h"])
        if shutil.which("avr-gcc"):
            cmd = [sys.executable, str(ROOT / "xplat.py")]
            subprocess.run([*cmd, "configure"], cwd=self.consumer, check=True, capture_output=True)
            subprocess.run([*cmd, "build", "--locked"], cwd=self.consumer, check=True, capture_output=True)


    def test_extensions_cannot_override_existing_facts_or_target_identity(self):
        path = self.consumer / "outputs.json"
        original = json.loads(path.read_bytes())
        for update, error in [
                ({"board": "other-board"}, "board/SoC identity"),
                ({"revision": "other-rev"}, "board/SoC identity"),
                ({"soc": "other-soc"}, "board/SoC identity"),
                ({"pins": {"gpio.PB5": 13}}, "gpio.PB5.*atmega328p"),
                ({"peripherals": {"uart.USART0": {}}}, "uart.USART0.*atmega328p"),
                ({"routes": {"link": {}}}, "link.*atmega328p-16mhz"),
                ({"pins": {}, "peripherals": {}, "routes": {}}, "no additional resources"),
                ({"memory": {}}, "unknown.*memory")]:
            with self.subTest(update=update):
                path.write_text(json.dumps({**original, **update}))
                with self.assertRaisesRegex(ValueError, error):
                    resolve(self.project, ROOT)
        project = json.loads(self.project.read_bytes())
        project["hardware"]["extensions"].append("second.json")
        self.project.write_text(json.dumps(project))
        path.write_text(json.dumps(original))
        second = self.consumer / "second.json"
        second.write_text(json.dumps(original))
        with self.assertRaisesRegex(ValueError, "duplicate extension.*portb-outputs"):
            resolve(self.project, ROOT)
        second.write_text(json.dumps({**original, "id": "other"}))
        with self.assertRaisesRegex(ValueError, "gpio.PB1.*portb-outputs"):
            resolve(self.project, ROOT)

    def test_additions_share_canonical_selectors_and_follow_package_filters(self):
        pack = self.consumer / "outputs.json"
        original = json.loads(pack.read_bytes())
        pins = original.pop("pins")
        pack.write_text(json.dumps(original))
        second = {key: original[key] for key in ("schema", "kind", "board", "revision", "soc")}
        second.update(id="extra-pads", pins=pins)
        pads = self.consumer / "pads.json"
        pads.write_text(json.dumps(second))
        project = json.loads(self.project.read_bytes())
        project["hardware"]["extensions"].append("pads.json")
        self.project.write_text(json.dumps(project))
        self.assertEqual(resolve(self.project, ROOT)[0]["hardware"]["soc"]["pins"]["gpio.PB1"], 9)
        second["pins"]["gpio.PB1"] = 13
        pads.write_text(json.dumps(second))
        with self.assertRaisesRegex(ValueError, "duplicate pin selector"):
            resolve(self.project, ROOT)

        consumer = self.root / "g4"
        shutil.copytree(ROOT / "examples/hardware/dual-uart", consumer)
        project_path = consumer / "project.json"
        project = json.loads(project_path.read_bytes())
        project["hardware"]["extensions"] = ["pads.json"]
        project_path.write_text(json.dumps(project))
        second.update(board="nucleo-g474re", soc="stm32g474", pins={"gpio.PZ99": 999},
                      routes={"unbonded": {"instance": "uart.USART2", "pins": {"tx": "gpio.PZ99"}, "function": 7}})
        (consumer / "pads.json").write_text(json.dumps(second))
        with self.assertRaisesRegex(ValueError, "invalid or repeated pins in unbonded"):
            resolve(project_path, ROOT)


class StreamTransferTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.consumer = self.root / "consumer"
        shutil.copytree(ROOT / "examples/stream-transfer", self.consumer)
        self.records = [bytes.fromhex("007eff80"), b"AB\x00\x7f"]

    def run_vectors(self, target, runner):
        command = [sys.executable, str(ROOT / "xplat.py")]
        for operation in (("configure", "--target", target), ("test", "--target", target, "--locked")):
            process = subprocess.run([*command, *operation], cwd=self.consumer, capture_output=True, text=True)
            self.assertEqual(process.returncode, 0, f"{' '.join(operation)}\n{process.stdout}{process.stderr}")
        image = self.consumer / "build" / target / "current"
        evidence = json.loads((image / "test-result.json").read_bytes())
        self.assertEqual(evidence["runner"], runner)
        self.assertEqual(evidence["level"], "host" if runner == "posix" else "model")
        self.assertEqual(evidence["captures"], ["", "007eff80", "4142007f", "", "11223344"])
        return image / "app.elf"

    def test_posix_pipes_and_incomplete_record(self):
        elf = self.run_vectors("host", "posix")
        wire = b"".join(self.records)
        self.assertEqual(subprocess.run([elf], input=wire, capture_output=True, timeout=5, check=True).stdout, wire)
        broken = subprocess.run([elf], input=wire + b"!", capture_output=True, timeout=5)
        self.assertEqual(broken.stdout, wire)
        self.assertNotEqual(broken.returncode, 0)

    def test_posix_capture_waits_for_end_of_observation(self):
        app = self.root / "app.elf"
        app.write_text("#!/usr/bin/env python3\n"
                       "import os, time\n"
                       "os.write(1, os.read(0, 1))\n"
                       "assert os.read(0, 1) == b''\n"
                       "if os.fork() == 0:\n"
                       "    time.sleep(0.25)\n"
                       "    os.write(1, b'late')\n"
                       "    os._exit(23)\n")
        app.chmod(0o700)
        steps = [{"input": "61", "wait_ms": 100, "output": "61"}]
        with self.assertRaisesRegex(ValueError, "unexpected trailing application output"):
            posix_capture(steps, app, os.environ)

    def test_silent_stream_capture_is_an_observation(self):
        (self.consumer / "app/main.c").write_text(
            "#include <stdio.h>\nint main(void) { while (getchar() != EOF) {} return 0; }\n")
        (self.consumer / "vectors.json").write_text(json.dumps(
            {"schema": 1, "steps": [{"input": "00", "output": "", "wait_ms": 100}]}))
        cli = [sys.executable, ROOT / "xplat.py"]
        subprocess.run([*cli, "test"], cwd=self.consumer, capture_output=True, check=True)
        subprocess.run([*cli, "verify", "--require-test"], cwd=self.consumer, capture_output=True, check=True)
        evidence = json.loads((self.consumer / "build/host/current/test-result.json").read_bytes())
        self.assertEqual(evidence["captures"], [""])

    @unittest.skipUnless(shutil.which("avr-gcc") and
                         (Path(os.environ.get("XPLAT_SIMAVR_PREFIX", "/usr")) / "include/simavr/sim_avr.h").is_file(),
                         "requires avr-gcc and libsimavr-dev")
    def test_avr_serial_delivers_four_octets_across_two_wakeups(self):
        self.run_vectors("avr", "simavr")

    @unittest.skipUnless(shutil.which("arm-none-eabi-gcc") and shutil.which("renode"),
                         "requires GNU Arm and Renode")
    def test_freertos_renode_delivers_the_same_records(self):
        self.run_vectors("g474-freertos", "renode")


    def test_invalid_vector_limits_and_changed_digest(self):
        path = self.root / "vectors.json"
        image = self.root / "image"
        plan = {"test": {"files": {"vectors": "vectors.json"}}, "inputs": {}}
        step = {"input": "ff", "output": "", "wait_ms": 1}
        for steps in [[], [dict(step, input="zz")], [dict(step, output="f")], [dict(step, wait_ms=True)],
                      [dict(step, wait_ms=0)], [dict(step, wait_ms=2001)], [dict(step, input="aa" * 65)],
                      [step] * 33, [dict(step, wait_ms=2000)] * 3]:
            with self.subTest(steps=steps):
                path.write_text(json.dumps({"schema": 1, "steps": steps}))
                plan["inputs"]["vectors.json"] = hashlib.sha256(path.read_bytes()).hexdigest()
                with self.assertRaisesRegex(ValueError, "stream vector"):
                    steps_for(plan, image)
        path.write_text(json.dumps({"schema": 1, "steps": [step]}))
        with self.assertRaisesRegex(ValueError, "changed stream vectors"):
            steps_for(plan, image)

    def test_incorrect_expectation_refuses_test_and_preserves_previous_evidence(self):
        elf = self.run_vectors("host", "posix")
        evidence = elf.parent / "test-result.json"
        committed = evidence.read_bytes()
        path = self.consumer / "vectors.json"
        corpus = json.loads(path.read_bytes())
        corpus["steps"][-1]["output"] = "ff"
        path.write_text(json.dumps(corpus))
        cmd = [sys.executable, str(ROOT / "xplat.py")]
        stale = subprocess.run([*cmd, "test", "--locked"], cwd=self.consumer, capture_output=True, text=True)
        self.assertNotEqual(stale.returncode, 0)
        self.assertIn("vectors.json", stale.stderr)
        subprocess.run([*cmd, "configure"], cwd=self.consumer, check=True, capture_output=True)
        rejected = subprocess.run([*cmd, "test", "--locked"], cwd=self.consumer, capture_output=True, text=True)
        self.assertNotEqual(rejected.returncode, 0)
        self.assertIn("stream outputs", rejected.stderr)
        self.assertEqual(evidence.read_bytes(), committed)
