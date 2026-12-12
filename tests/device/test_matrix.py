"""Route and own devices through a consumer board package, without an SDK."""
import json
from pathlib import Path
import tempfile
import unittest

from xplat_engine.model.manifest import Inputs
from xplat_engine.resolver.devices import resolve_hardware


ROOT = Path(__file__).resolve().parents[2]


class MatrixTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.target = {"id": "example", "board": "matrix", "revision": "v1", "domain": "native-owned",
                       "backend": "native", "owner": "native-owned"}
        header = {"schema": 1}
        self.board = dict(header, kind="board", id="matrix", revision="v1", module="module.json",
                          clocks={"bus": 1000000}, connectors={"j1": {"1": "gpio.P1", "2": "gpio.P2"}},
                          routes={"link": {"instance": "uart.A", "function": 1,
                                           "pins": {"tx": "gpio.P1", "rx": "gpio.P2"}}})
        self.module = dict(header, kind="module", id="radio", part="part.json", antenna="pcb",
                           storage={"flash_bytes": 4194304, "psram_bytes": 0},
                           pins=["gpio.P1", "gpio.P2", "gpio.P3"], reserved={"flash": ["gpio.P4"]})
        self.part = dict(header, kind="part", id="mcua", package="LGA", soc="soc.json", memory={})
        uart = {"contract": "bus.stream@1", "provider": "stream", "selector": 0, "clock": "bus",
                "parameters": {}, "matrix": {"tx": "out", "rx": "in"}, "claims": ["irq.UART"],
                "pinmux": {"tx": {"gpio.P1": [0]}, "rx": {"gpio.P2": [0]}}}
        self.soc = dict(header, kind="soc", id="mcu", core="@xplat/platform/hardware/cores/esp32s3-lx7.json",
                        memory={}, clocks={"bus": {"max_hz": 1000000}}, dma={}, timers={}, triggers={},
                        pins={"gpio.P1": 1, "gpio.P2": 2, "gpio.P3": 3, "gpio.P4": 4},
                        gpio_matrix={"function": 1, "input_only": ["gpio.P2"], "strapping": [],
                                     "io": {"clock": "bus", "provider": "stream", "contract": "bus.io@1"}},
                        sdk_pools={"dma.DMA": 2}, peripherals={"uart.A": uart}, interrupts={"irq.UART": 8})
        self.request = {"board": "board.json", "devices": {"peer": {"route": "link", "params": {}}},
                        "bindings": {"app": {"link": "peer"}}}
        self.modules = {"app": {"device_requires": {"link": {"contract": "bus.stream@1", "params": {}}}},
                        "stream": {"provides": {"bus.stream": 1}, "device_bindings": {
                            "bus.stream@1": {"header": "bus.h", "type": "bus", "init": "start",
                                             "fields": ["selector", "pin.tx", "pin.rx"]}}}}

    def solve(self):
        self.inputs = Inputs(self.root, ROOT)
        for key in ("board", "module", "part", "soc"):
            (self.root / (key + ".json")).write_text(json.dumps(getattr(self, key)))
        return resolve_hardware(self.request, self.target, self.modules, self.inputs)

    def test_matrix_routes_irq_and_module_identity(self):
        result = self.solve()
        self.assertEqual(result["hardware"]["storage"]["flash_bytes"], 4194304)
        self.assertEqual(result["resource_assignments"]["irq.UART"], {"owner": "peer"})
        self.assertIn("0UL, 1UL, 2UL", result["generated"]["generated/xp_devices.c"])
        previous = self.inputs.digests["project/module.json"]
        self.module["storage"]["flash_bytes"] *= 2
        self.assertEqual(self.solve()["hardware"]["storage"]["flash_bytes"], 8388608)
        self.assertNotEqual(previous, self.inputs.digests["project/module.json"])

    def test_module_fixed_clocks_obey_soc_constraints(self):
        self.module["clocks"] = {"xtal": 26000000}
        with self.assertRaisesRegex(ValueError, "unknown clock xtal"):
            self.solve()
        self.soc["clocks"]["xtal"] = {"max_hz": 24000000}
        with self.assertRaisesRegex(ValueError, "xtal.*24000000"):
            self.solve()
        self.soc["clocks"]["xtal"]["max_hz"] = 40000000
        self.assertEqual(self.solve()["hardware"]["clocks"], {"bus": 1000000, "xtal": 26000000})

    def test_claims_also_obey_visibility_and_implicit_resources(self):
        for resource, owner in [("irq.UART", "peer"), ("gpio.P3", "connector"),
                                ("gpio.P4", "flash"), ("dma.DMA", "sdk")]:
            with self.subTest(resource=resource):
                self.request["claims"] = [{"resource": resource, "owner": "other"}]
                with self.assertRaisesRegex(ValueError, resource + ".*" + owner + ".*other"):
                    self.solve()

    def test_sdk_pool_requires_native_execution_and_ownership(self):
        original = self.target.copy()
        for field, value in (("domain", "platform-owned"), ("backend", "gnu"),
                             ("owner", "platform-owned"), ("owner", None)):
            with self.subTest(field=field, value=value):
                self.target = original.copy()
                if value:
                    self.target[field] = value
                else:
                    del self.target[field]
                with self.assertRaisesRegex(ValueError, "SDK pools need a native owner"):
                    self.solve()

    def test_matrix_selectors_are_physical_even_with_different_default_providers(self):
        alias = dict(self.soc["peripherals"]["uart.A"], provider="alternate")
        self.soc["peripherals"]["uart.B"] = alias
        for provider in ("alternate", None):
            with self.subTest(provider=provider):
                if not provider:
                    del alias["provider"]
                with self.assertRaisesRegex(ValueError, "selector 0 aliases uart.A and uart.B"):
                    self.solve()

    def test_claimants_cannot_impersonate_a_reserved_owner(self):
        self.board["reserved"] = {"status": ["gpio.P3"]}
        for owner in ("sdk.example", "module.radio.flash", "board.matrix.status"):
            with self.subTest(owner=owner):
                self.request["claims"] = [{"resource": "dma.DMA", "owner": owner, "requires": {"units": 1}}]
                with self.assertRaisesRegex(ValueError, "owner.*" + owner):
                    self.solve()
        del self.request["claims"]
        self.request["devices"]["sdk.example"] = self.request["devices"].pop("peer")
        self.request["bindings"]["app"]["link"] = "sdk.example"
        with self.assertRaisesRegex(ValueError, "owner.*sdk.example"):
            self.solve()

    def test_module_hardware_claims_cannot_be_extended_by_an_unrelated_owner(self):
        self.modules["stream"]["hardware_claims"] = [{"resource": "dma.DMA", "requires": {"units": 1}}]
        self.request["claims"] = [{"resource": "clock.bus", "owner": "stream", "frequency_hz": 1000000}]
        with self.assertRaisesRegex(ValueError, "claim.*owner stream"):
            self.solve()
        self.request["claims"][0]["owner"] = "other"
        self.assertEqual(self.solve()["resource_assignments"]["dma.DMA"]["requests"], {"stream": 1})
        self.modules["sdk.example"] = self.modules.pop("stream")
        with self.assertRaisesRegex(ValueError, "module.*owner sdk.example"):
            self.solve()

    def test_nonexistent_package_pin_is_named(self):
        self.board["routes"]["link"]["pins"]["tx"] = "gpio.P9"
        with self.assertRaisesRegex(ValueError, "matrix@v1.*link.*gpio.P9"):
            self.solve()

    def test_illegal_matrix_direction_missing_signal_and_fixed_mux(self):
        route = self.board["routes"]["link"]
        route["function"] = 0
        self.assertEqual(self.solve()["device_bindings"]["instances"]["peer"]["function"], 0)
        route["pins"] = {"tx": "gpio.P2", "rx": "gpio.P1"}
        with self.assertRaisesRegex(ValueError, r"uart.A.tx.*gpio.P2"):
            self.solve()
        route["function"] = 1
        with self.assertRaisesRegex(ValueError, "gpio.P2.*input-only"):
            self.solve()
        del route["pins"]["tx"]
        with self.assertRaisesRegex(ValueError, "signals"):
            self.solve()

    def test_board_cannot_restore_a_module_pin_or_duplicate_storage(self):
        self.board["connectors"]["j1"]["3"] = "gpio.P4"
        with self.assertRaisesRegex(ValueError, "gpio.P4.*radio"):
            self.solve()
        self.board["storage"] = self.module["storage"]
        with self.assertRaisesRegex(ValueError, "storage"):
            self.solve()

    def test_sdk_owned_timer_does_not_offer_a_fictitious_static_divider(self):
        self.soc["timers"]["PWM"] = {"channels": [], "clock": "bus", "parameters": {"width_bits": 14},
                                      "divider_owner": "sdk"}
        self.request["claims"] = [{"resource": "timer.PWM", "owner": "pwm"}]
        self.assertEqual(self.solve()["resource_assignments"]["timer.PWM"], {"owner": "pwm"})
        self.soc["timers"]["PWM"]["channels"] = ["CH0"]
        with self.assertRaisesRegex(ValueError, "SDK divider"):
            self.solve()
        self.soc["timers"]["PWM"]["channels"] = []
        self.soc["timers"]["PWM"]["prescalers"] = 1
        with self.assertRaisesRegex(ValueError, "SDK divider"):
            self.solve()

    def test_implicit_exclusions_are_not_bypassed_by_extensions(self):
        self.board["reserved"] = {"usb": ["gpio.P1"]}
        with self.assertRaisesRegex(ValueError, "gpio.P1.*usb.*peer"):
            self.solve()
        self.board.pop("reserved")
        self.soc["gpio_matrix"]["strapping"] = ["gpio.P1"]
        with self.assertRaisesRegex(ValueError, "gpio.P1.*strapping.*peer"):
            self.solve()
        self.request["extensions"] = ["extension.json"]
        (self.root / "extension.json").write_text(json.dumps({
            "schema": 1, "kind": "board-extension", "id": "more", "board": "matrix",
            "revision": "v1", "soc": "mcu", "pins": {"gpio.P5": 5}}))
        with self.assertRaisesRegex(ValueError, "extension.*silicon"):
            self.solve()
