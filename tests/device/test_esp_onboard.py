"""A hard-wired peripheral owns its pads even with the optional driver absent."""
import json
from pathlib import Path
import tempfile
import unittest

from xplat_engine.model.manifest import Inputs
from xplat_engine.resolver.devices import resolve_hardware

ROOT = Path(__file__).resolve().parents[2]
P4 = json.loads((ROOT / "platform/targets/esp32p4-idf.json").read_text())
PHY = {"rxdv": 28, "rxd0": 29, "rxd1": 30, "mdc": 31, "txd0": 34,
       "txd1": 35, "txen": 49, "clk": 50, "reset": 51, "mdio": 52}


class OnboardTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name)
        self.request = {"devices": {"nic": {"route": "ethernet", "params": {}}},
                        "bindings": {"app": {"network": "nic"}}}
        self.modules = {
            "app": {"device_requires": {"network": {"contract": "device.idf-emac@1", "params": {}}}},
            "esp-idf.emac": {"provides": {"device.idf-emac": 1}, "device_bindings": {
                "device.idf-emac@1": {"header": "emac.h", "type": "emac", "init": "emac_init",
                                      "fields": ["pin." + key for key in PHY]}}}}

    def solve(self, **kwargs):
        modules = self.modules if self.request.get("devices") else {}
        return resolve_hardware(self.request, P4, modules, Inputs(self.path, ROOT), **kwargs)

    def test_rmii_iomux_and_gpio_management_signals_and_irq(self):
        result = self.solve()
        device = result["device_bindings"]["instances"]["nic"]
        self.assertEqual(device["pins"], PHY)
        self.assertEqual(device["function"], 3)
        self.assertEqual(set(device["matrix_signals"]), {"mdc", "mdio", "reset"})
        self.assertEqual(device["binding"]["values"], list(PHY.values()))
        resources = result["resource_assignments"]
        for resource in ["emac.EMAC0", "irq.EMAC0", *(f"gpio.GPIO{n}" for n in PHY.values())]:
            self.assertEqual(resources[resource], {"owner": "nic"})
        self.assertEqual(result["hardware"]["soc"]["interrupts"]["irq.EMAC0"], 92)

    def test_raw_claims_never_reuse_the_phy_pads(self):
        for settings, owner in ((self.request, "nic"), ({}, "ethernet")):
            for pin in PHY.values():
                self.request = dict(settings, claims=[{"owner": "extra", "resource": f"gpio.GPIO{pin}"}])
                with self.subTest(pin=pin, owner=owner), self.assertRaisesRegex(ValueError, owner + ".*extra"):
                    self.solve()

    def test_extension_cannot_release_onboard_pins_or_redirect_fixed_signals(self):
        model = self.solve()["hardware"]
        route = model["board"]["routes"]["ethernet"]
        self.request = {"extensions": ["extra.json"]}
        for altered, error in [(dict(route, matrix_signals=["mdc", "mdio", "reset", "txen"]), "txen"),
                               (dict(route, pins=dict(route["pins"], clk="gpio.GPIO23")), "clk")]:
            (self.path / "extra.json").write_text(json.dumps({
                "schema": 1, "kind": "board-extension", "id": "alt", "board": P4["board"],
                "revision": P4["revision"], "soc": "esp32p4", "routes": {"other": altered}}))
            with self.subTest(error=error), self.assertRaisesRegex(ValueError, error):
                self.solve()

    def test_sdmmc_and_audio_can_coexist_with_ethernet(self):
        resources = ["usb.OTG_HS", "mipi.CSI", "mipi.DSI", "irq.USB_OTG", "irq.CSI", "irq.DSI",
                     "irq.CSI_BRIDGE", "irq.DSI_BRIDGE", "isp.ISP", "irq.ISP", "ldo.LDO3", "ldo.LDO4"]
        av = {"provides": {}, "device_bindings": {}, "hardware_claims": [{"resource": r} for r in resources]}
        self.modules["esp-idf.p4-av"] = av
        for route, suffix, pins, params, expected in (
                ("audio", "i2s", "mclk bclk ws dout din", {"sample_rate": 16000}, [0, 13, 12, 10, 9, 11, 16000]),
                ("sdcard", "sdmmc", "d0 d1 d2 d3 cmd clk", {}, [0, 39, 40, 41, 42, 44, 43])):
            capability = "device.idf-" + suffix
            contract = capability + "@1"
            av["provides"][capability] = 1
            av["device_bindings"][contract] = {
                "header": "av.h", "type": "xp_" + suffix, "init": "init_" + suffix,
                "fields": ["selector", *("pin." + field for field in pins.split()),
                           *("param." + field for field in params)]}
            self.modules["app"]["device_requires"][route] = {"contract": contract, "params": params}
            self.request["devices"][route] = {"route": route, "params": params}
            self.request["bindings"]["app"][route] = route
            result = self.solve()
            instance = result["device_bindings"]["instances"][route]
            self.assertEqual(instance["binding"]["values"], expected)
            self.assertEqual(result["resource_assignments"]["irq." + suffix.upper() + "0"], {"owner": route})

        for resource in resources:
            self.assertEqual(result["resource_assignments"][resource], {"owner": "esp-idf.p4-av"})

    def test_dynamic_allocations_are_budgeted_without_claiming_specific_channels(self):
        self.modules["esp-idf.emac"]["hardware_claims"] = [{"resource": "dma.DW_GDMA", "requires": {"units": 2}}]
        self.request["claims"] = [{"owner": "bsp", "resource": "dma.DW_GDMA", "requires": {"units": 2}}]
        pool = self.solve()["resource_assignments"]["dma.DW_GDMA"]
        self.assertEqual(pool["capacity"], 4)
        self.assertEqual(pool["requests"], {"bsp": 2, "esp-idf.emac": 2})
        self.request["claims"][0]["requires"]["units"] = 3
        with self.assertRaisesRegex(ValueError, "dma.DW_GDMA.*bsp.*esp-idf.emac"):
            self.solve()
        self.request["claims"][0]["requires"]["units"] = True
        with self.assertRaisesRegex(ValueError, "integer"):
            self.solve()

    def test_s3_station_owns_fixed_devices_and_budgets_dynamic_channels(self):
        target = json.loads((ROOT / "platform/targets/esp32s3-idf55.json").read_text())
        fixed = ["adc.ADC1", "mcpwm.CAPTURE0", "twai.TWAI0", "irq.RMT", "irq.PCNT", "irq.PWM0", "irq.TWAI0"]
        dynamic = ["timer.GPTIMER", "rmt.TX", "pcnt.UNIT"]
        module = {"hardware_claims": [{"resource": value} for value in fixed] +
                  [{"resource": value, "requires": {"units": 1}} for value in dynamic]}
        result = resolve_hardware({}, target, {"station": module}, Inputs(self.path, ROOT))
        for resource in fixed:
            self.assertEqual(result["resource_assignments"][resource], {"owner": "station"})
        for resource in dynamic:
            pool = result["resource_assignments"][resource]
            self.assertEqual(pool["capacity"], 4)
            self.assertEqual(pool["requests"], {"station": 1})
        with self.assertRaisesRegex(ValueError, "rmt.TX.*capacity"):
            resolve_hardware({"claims": [{"resource": "rmt.TX", "owner": "more", "requires": {"units": 4}}]},
                             target, {"station": module}, Inputs(self.path, ROOT))

    def test_disabled_board_wiring_and_dynamic_pools_are_not_fixture_endpoints(self):
        self.request = {}
        for resource in ["gpio.GPIO52", "dma.AHB_GDMA"]:
            fixture = {"scope": "model", "id": "fixture.example", "claims": [], "shared": {resource: "observe"},
                       "write_buffers": {}}
            with self.subTest(resource=resource), self.assertRaisesRegex(ValueError, "product owner"):
                self.solve(fixture=fixture)
