"""Resolve actual ESP providers and a board supplied entirely by an out-of-tree consumer."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from xplat_engine.resolver import resolve

ROOT = Path(__file__).resolve().parents[2]
# Target, TX1, RX1, Flash MiB, PSRAM MiB, ABI, module (direct part on P4).
ASSEMBLIES = [
    ("esp32-idf", 17, 16, 4, 0, "windowed", "esp32-wroom-32e-n4"),
    ("esp32s3-idf55", 17, 18, 8, 8, "windowed", "esp32-s3-wroom-1-n8r8"),
    ("esp32c3-idf", 10, 3, 4, 0, "ilp32", "esp32-c3-mini-1-n4"),
    ("esp32c6-idf", 18, 19, 8, 0, "ilp32", "esp32-c6-wroom-1-n8"),
    ("esp32s2-idf", 15, 16, 4, 2, "windowed", "esp32-s2-wrover"),
    ("esp32c2-idf", 10, 18, 4, 0, "ilp32", "esp8684-mini-1-h4x"),
    ("esp32h2-idf", 10, 11, 4, 0, "ilp32", "esp32-h2-mini-1-h4s"),
    ("esp32c5-idf", 23, 24, 8, 8, "ilp32", "esp32-c5-wroom-1-n8r8"),
    ("esp32p4-idf", 21, 22, 16, 32, "ilp32f", "esp32-p4-rev1"),
]


class EspConsumerTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name)
        self.project = {
            "schema": 2, "name": "station", "target": "esp32s3-idf55", "profile": "standard",
            "application": "app", "providers": {},
            "manifests": ["component.json", "@xplat/platform/contracts/core/component.json",
                          "@xplat/platform/providers/native/esp-idf/io/provider.json"],
            "hardware": {"devices": {}, "bindings": {"app": {}}}}
        self.module = {
            "schema": 2, "kind": "component", "id": "app", "version": "1.0.0", "sources": ["app.c"],
            "headers": [], "dependencies": [], "requires": {}, "provides": {}, "uses": [], "device_requires": {}}
        (self.path / "app.c").write_text('#include "xp_devices.h"\nvoid app_main(void) { (void)xp_devices_init(); }\n')
        self.bind("peer", "uart1", "uart", baudrate=115200)

    def bind(self, name, route, kind, **params):
        self.module["device_requires"][name] = {"contract": "device.idf-" + kind + "@1", "params": params}
        self.project["hardware"]["devices"][name] = {"route": route, "params": params}
        self.project["hardware"]["bindings"]["app"][name] = name

    def save(self, path, value):
        (self.path / path).write_text(json.dumps(value) + "\n", encoding="utf-8")

    def solve(self, target=None):
        self.save("component.json", self.module)
        self.save("project.json", self.project)
        return resolve(self.path / "project.json", ROOT, target=target)[0]

    def test_all_nine_targets_feed_real_provider_and_input_hashes(self):
        for target, tx, rx, flash, ram, abi, package in ASSEMBLIES:
            with self.subTest(target=target):
                plan = self.solve(target)
                hw = plan["hardware"]
                self.assertEqual(hw.get("module", hw["part"])["id"], package)
                self.assertEqual(hw["storage"]["flash_bytes"], flash << 20)
                self.assertEqual(hw["storage"]["psram_bytes"], ram << 20)
                self.assertEqual(plan["abi"]["call_abi"], abi)
                self.assertEqual(plan["abi"]["soc_id"], plan["build"]["config"]["board"])
                self.assertEqual(plan["device_bindings"]["instances"]["peer"]["binding"]["values"],
                                 [1, tx, rx, 115200])
                self.assertIn(f"1UL, {tx}UL, {rx}UL, 115200UL", plan["generated"]["generated/xp_devices.c"])
                self.assertEqual(plan["resource_assignments"]["irq.UART1"]["owner"], "peer")
                self.assertEqual(plan["resource_assignments"]["uart.UART0"]["owner"], "target." + target)
                for level in ["architecture", "core", "soc", "part", "module", "board"]:
                    if level in hw:
                        directory = "platform/platform/hardware/" + level + "s/"
                        self.assertTrue(any(key.startswith(directory) for key in plan["inputs"]), directory)
                self.assertTrue(any(key.endswith("/idf.defaults") for key in plan["inputs"]))

    def test_auxiliary_engines_are_not_application_cores(self):
        for target, *_ in ASSEMBLIES:
            with self.subTest(target=target):
                abi = self.solve(target)["abi"]
                chip = abi["soc_id"]
                self.assertEqual(abi["cores"], 2 if chip in ("esp32", "esp32s3", "esp32p4") else 1)
                self.assertIs(abi["ulp_fsm"], chip in ("esp32", "esp32s2", "esp32s3"))
                self.assertIs(abi["riscv_coproc"], chip in ("esp32s2", "esp32s3"))
                self.assertIs(abi["lp_core"], chip in ("esp32c5", "esp32c6", "esp32p4"))
        self.module["abi"] = {"lp_core": True}
        with self.assertRaisesRegex(ValueError, "lp_core"):
            self.solve("esp32h2-idf")
        self.assertTrue(self.solve("esp32c6-idf")["abi"]["lp_core"])

    def test_module_crystal_survives_sdk_auto_detection(self):
        expected_mhz = {"esp32c2-idf": 26, "esp32h2-idf": 32, "esp32c5-idf": 48}
        for target, *_ in ASSEMBLIES:
            with self.subTest(target=target):
                hw = self.solve(target)["hardware"]
                xtal = expected_mhz.get(target, 40) * 1000000
                self.assertEqual(hw["clocks"]["xtal"], xtal)
                if "module" in hw:
                    self.assertEqual(hw["module"]["clocks"]["xtal"], xtal)
        board = json.loads((ROOT / "platform/hardware/boards/esp32-c5-devkitc-1/v1.2.json").read_bytes())
        board["module"] = "@xplat/platform/hardware/modules/esp32-c5-wroom-1-n8r8.json"
        self.project["hardware"]["board"] = "board.json"
        # The module provides the crystal. The independent board bus stays at 40 MHz.
        self.assertEqual(board["clocks"], {"apb": 40000000})
        for clocks in ({"apb": 40000000}, {"apb": 40000000, "xtal": 48000000}):
            with self.subTest(clocks=clocks):
                self.save("board.json", dict(board, clocks=clocks))
                plan = self.solve("esp32c5-idf")
                self.assertEqual(plan["hardware"]["clocks"], {"apb": 40000000, "xtal": 48000000})
        board["clocks"]["xtal"] = 40000000
        self.save("board.json", board)
        with self.assertRaisesRegex(ValueError, "esp32-c5-devkitc-1@v1.2.*xtal.*esp32-c5-wroom.*48000000"):
            self.solve("esp32c5-idf")

    def test_external_c6_is_not_a_native_radio_or_a_source_of_free_pads(self):
        plan = self.solve("esp32p4-idf")
        for key in ("wifi", "ble", "ieee802154"):
            self.assertIs(plan["abi"][key], False)
        pins = {f"gpio.GPIO{i}" for i in (14, 15, 16, 17, 18, 19, 54)}
        self.assertEqual(set(plan["hardware"]["board"]["reserved"]["c6"]), pins)
        for pin in sorted(pins):
            with self.subTest(pin=pin):
                self.assertEqual(plan["resource_assignments"][pin]["policy"], "reserved")
                self.project["hardware"]["claims"] = [{"owner": "aux", "resource": pin}]
                with self.assertRaisesRegex(ValueError, f"{pin}.*c6.*aux"):
                    self.solve("esp32p4-idf")

    def test_selected_external_provider_supplies_the_static_binding(self):
        driver = self.path / "driver"
        shutil.copytree(ROOT / "platform/providers/native/esp-idf/io", driver)
        provider = json.loads((driver / "provider.json").read_bytes())
        provider["id"] = "station.driver"
        self.save("driver/provider.json", provider)
        self.project["manifests"].append("driver/provider.json")
        self.project["providers"]["device.idf-uart"] = provider["id"]
        plan = self.solve()
        self.assertEqual(plan["providers"]["device.idf-uart"], "station.driver")
        self.assertEqual(plan["device_bindings"]["instances"]["peer"]["provider"], "station.driver")
        self.assertIn("project/driver/src/io.c", plan["sources"])
        self.assertNotIn("esp-idf.io", plan["modules"])
        del provider["device_bindings"]["device.idf-uart@1"]
        self.save("driver/provider.json", provider)
        with self.assertRaisesRegex(ValueError, "static binding ABI.*device.idf-uart"):
            self.solve()

    def test_customer_board_and_target_need_no_engine_changes(self):
        board = json.loads((ROOT / "platform/hardware/boards/esp32-s3-devkitc-1/v1.1.json").read_bytes())
        board.update(id="station-board", revision="rev-a",
                     module="@xplat/platform/hardware/modules/esp32-s3-wroom-1-n8r8.json")
        board["routes"]["uart1"].update(function=1, pins={"tx": "gpio.GPIO4", "rx": "gpio.GPIO5"})
        target = json.loads((ROOT / "platform/targets/esp32s3-idf55.json").read_bytes())
        target.update(id="station-idf", board=board["id"], revision=board["revision"], hardware="board.json")
        target["files"]["board_defaults"] = "station.defaults"
        self.save("board.json", board)
        self.save("target.json", target)
        (self.path / "station.defaults").write_text("CONFIG_ESPTOOLPY_FLASHSIZE_8MB=y\n")
        self.project.update(target="station-idf", target_manifests=["target.json"])
        plan = self.solve()
        command = [sys.executable, str(ROOT / "xplat.py"), "resolve", "--project", "project.json"]
        external = json.loads(subprocess.check_output(command, cwd=self.path))
        self.assertEqual(external["device_bindings"], plan["device_bindings"])
        self.assertEqual(external["device_bindings"]["instances"]["peer"]["pins"], {"tx": 4, "rx": 5})
        for path in ("board.json", "target.json", "station.defaults"):
            self.assertIn("project/" + path, external["inputs"])
        self.save("shadow.json", board)
        self.project["hardware"]["board"] = "shadow.json"
        with self.assertRaisesRegex(ValueError, "shadow.json.*target.*board.json"):
            self.solve()
        self.project["hardware"]["board"] = "./board.json"
        board["routes"]["uart1"]["pins"]["tx"] = "gpio.GPIO6"
        self.save("board.json", board)
        self.assertNotEqual(plan["inputs"]["project/board.json"], self.solve()["inputs"]["project/board.json"])
        board["routes"]["uart1"]["pins"]["tx"] = "gpio.GPIO35"
        self.save("board.json", board)
        with self.assertRaisesRegex(ValueError, "station-board@rev-a.*GPIO35.*psram.*peer"):
            self.solve()

    def test_unavailable_exposed_input_only_and_console_pads(self):
        for pad, reason in [(0, "strapping"), (19, "usb"), (35, "psram"), (39, "jtag"),
                            (43, "target.esp32s3-idf55"), (30, "flash")]:
            with self.subTest(pad=pad):
                self.project["hardware"]["claims"] = [{"owner": "extra", "resource": f"gpio.GPIO{pad}"}]
                with self.assertRaisesRegex(ValueError, f"GPIO{pad}.*{reason}.*extra"):
                    self.solve()
        self.project["hardware"].pop("claims")
        self.bind("sensor", "gpio2", "gpio", output=True)
        with self.assertRaisesRegex(ValueError, "GPIO34.*input-only"):
            self.solve("esp32-idf")
        self.bind("sensor", "gpio2", "gpio", output=False)
        self.assertEqual(self.solve("esp32-idf")["device_bindings"]["instances"]["sensor"]["pins"], {"io": 34})

    def test_pwm_claims_the_timer_and_wireless_is_a_soc_fact(self):
        self.bind("lamp", "pwm0", "pwm", frequency_hz=1000)
        self.project["hardware"]["claims"] = [{"owner": "tick", "resource": "timer.LEDC0"}]
        with self.assertRaisesRegex(ValueError, "timer.LEDC0.*lamp.*tick"):
            self.solve()
        self.project["hardware"].pop("claims")
        self.module["abi"] = {"wifi": True}
        for target in ("esp32h2-idf", "esp32p4-idf"):
            with self.subTest(target=target), self.assertRaisesRegex(ValueError, "wifi"):
                self.solve(target)
        self.assertTrue(self.solve("esp32c5-idf")["abi"]["wifi_5ghz"])
