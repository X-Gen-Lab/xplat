"""Consumer-owned device type, deterministic binding inputs and target execution."""
import copy
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from xplat_engine.executors.link_avr import compile_probe
from xplat_engine.resolver import resolve


ROOT = Path(__file__).resolve().parents[1]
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
        soc_path = self.consumer / "soc.json"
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
            self.project.write_text(json.dumps(project))
            if previous is not None:
                result = subprocess.run([*cmd, "build", "--locked"], cwd=self.consumer, capture_output=True, text=True)
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(elf.read_bytes(), previous)
            subprocess.run([*cmd, "configure"], cwd=self.consumer, check=True, capture_output=True)
            subprocess.run([*cmd, "build", "--locked"], cwd=self.consumer, check=True, capture_output=True)
            image = elf.read_bytes()
            self.assertNotEqual(previous, image)
            observation = subprocess.check_output([probe, elf, "high" if high else "low"], text=True, timeout=10)
            self.assertIn("DDRB=22 PORTB=" + ("22" if high else "02"), observation)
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
