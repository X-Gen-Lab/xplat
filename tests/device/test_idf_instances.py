"""Resolve two real device instances per bus and their independent owners."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[2]


class IDFInstances(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.project = Path(folder.name) / "station" / "project.json"
        shutil.copytree(ROOT / "examples/native/esp-devices", self.project.parent)
        self.data = json.loads(self.project.read_bytes())

    def resolve(self, valid):
        self.project.write_text(json.dumps(self.data), encoding="utf-8")
        command = [sys.executable, str(ROOT / "xplat.py"), "resolve", "--project", str(self.project)]
        result = subprocess.run(command, cwd=self.project.parent, text=True, capture_output=True)
        if not valid:
            self.assertNotEqual(result.returncode, 0)
            self.assertNotIn("Traceback", result.stderr)
            return result.stderr
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def test_dual_ownership_and_compilation_inputs(self):
        plan = self.resolve(True)
        self.assertEqual(len(plan["device_bindings"]["instances"]), 9)
        self.assertEqual(plan["resource_assignments"]["irq.UART1"]["owner"], "uplink")
        self.assertEqual(plan["resource_assignments"]["irq.UART2"]["owner"], "downlink")
        self.assertEqual(plan["resource_assignments"]["irq.SPI2"]["owner"], "front-accel")
        self.assertEqual(plan["resource_assignments"]["irq.I2C1"]["owner"], "right-imu")
        self.assertIn("generated/xp_devices.c", plan["esp_idf"]["components"]["main"]["sources"])
        self.assertIn("xp_esp_idf_io", plan["esp_idf"]["components"]["main"]["requires"])
        self.assertIn("esp_driver_uart", plan["esp_idf"]["components"]["xp_esp_idf_io"]["priv_requires"])
        self.assertIn("xp_device_uplink = {1UL, 17UL, 18UL, 115200UL}", plan["generated"]["generated/xp_devices.c"])
        self.assertIn("xp_device_downlink = {2UL, 15UL, 16UL, 115200UL}", plan["generated"]["generated/xp_devices.c"])

    def test_station_owns_its_timing_and_twai_resources(self):
        resources = self.resolve(True)["resource_assignments"]
        for name in ("rmt.TX", "pcnt.UNIT", "timer.GPTIMER"):
            self.assertEqual(resources[name]["requests"], {"esp-idf.instrument": 1})
        self.assertEqual(resources["adc.ADC1"]["owner"], "esp-idf.instrument")
        self.data["hardware"]["claims"] = [{"owner": "other", "resource": "twai.TWAI0"}]
        self.assertIn("esp-idf.instrument", self.resolve(False))

    def test_dual_routes_conflict_and_recover(self):
        devices = self.data["hardware"]["devices"]
        for first, second in (("uplink", "downlink"), ("test-input", "test-output"),
                              ("left-imu", "right-imu"), ("front-accel", "back-accel")):
            with self.subTest(device=first):
                route = devices[first]["route"]
                devices[first]["route"] = devices[second]["route"]
                problem = self.resolve(False)
                self.assertIn(first, problem)
                self.assertIn(second, problem)
                devices[first]["route"] = route
        self.assertEqual(self.resolve(True)["target"], "esp32s3-idf55")

    def test_wrong_signal_direction_and_contract_refused(self):
        binding = self.data["hardware"]["bindings"]["diagnostic.io"]
        binding["sense"] = "test-output"
        self.assertIn("output", self.resolve(False))
        binding["sense"] = "left-imu"
        self.assertIn("contract mismatch", self.resolve(False))

    def test_p4_capture_owns_both_dmas_and_real_onboard_bindings(self):
        capture = ROOT / "examples/native/esp-p4-capture"
        self.project = self.project.parent.parent / "p4" / "project.json"
        shutil.copytree(capture, self.project.parent)
        self.data = json.loads(self.project.read_bytes())
        plan = self.resolve(True)
        resources = plan["resource_assignments"]
        self.assertEqual(resources["dma.DW_GDMA"]["requests"], {"esp-idf.p4-av": 2})
        self.assertEqual(resources["dma.AHB_GDMA"]["requests"], {"esp-idf.p4-av": 1})
        for name in ("usb.OTG_HS", "isp.ISP", "mipi.CSI", "mipi.DSI", "ldo.LDO3", "ldo.LDO4"):
            self.assertEqual(resources[name]["owner"], "esp-idf.p4-av")
        self.assertEqual(resources["irq.I2S0"]["owner"], "microphone")
        self.assertEqual(resources["irq.SDMMC0"]["owner"], "removable")
        bindings = plan["device_bindings"]["instances"]
        self.assertEqual(bindings["microphone"]["binding"]["values"], [0, 13, 12, 10, 9, 11, 16000])
        self.assertEqual(bindings["removable"]["binding"]["values"], [0, 39, 40, 41, 42, 44, 43])
        claims = [{"owner": "extra", "resource": "dma.DW_GDMA", "requires": {"units": 3}}]
        self.data["hardware"]["claims"] = claims
        self.assertIn("dma.DW_GDMA", self.resolve(False))
        claims[0] = {"owner": "extra", "resource": "gpio.GPIO39"}
        self.assertIn("removable", self.resolve(False))
        claims[0] = {"owner": "extra", "resource": "mipi.CSI"}
        self.assertIn("esp-idf.p4-av", self.resolve(False))
        del self.data["hardware"]["claims"]
        self.data["hardware"]["devices"]["microphone"]["params"]["sample_rate"] = 32000
        self.assertIn("sample_rate", self.resolve(False))

    def test_runtime_distinguishes_isa_and_selected_source(self):
        shutil.copytree(ROOT / "examples/native/esp-runtime/app", self.project.parent / "app",
                        dirs_exist_ok=True)
        self.data = json.loads((ROOT / "examples/native/esp-runtime/project.json").read_bytes())
        for target in ("esp32s3-idf55", "esp32c3-idf"):
            self.data["target"] = target
            plan = self.resolve(True)
            self.assertEqual(plan["providers"]["execution.work"], "runtime.esp-idf")
            self.assertIn("xp_runtime_esp_idf", plan["esp_idf"]["components"])
            self.assertTrue(any(path.endswith("esp-idf/runtime/src/execution.c") for path in plan["sources"]))
        self.data["target"] = "host"
        self.data["providers"] = {capability: "runtime.esp-idf"
                                  for capability in ("execution.work", "time.monotonic", "transport.stream")}
        self.assertIn("ESP-IDF target", self.resolve(False))
