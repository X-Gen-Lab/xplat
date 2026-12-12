"""Resolve the actual service consumers against compatible and incompatible boards."""
from hashlib import sha256
from pathlib import Path
import unittest

from xplat_engine.resolver import resolve

ROOT = Path(__file__).resolve().parents[2]
PRODUCT = ROOT / "products/esp-robot-gateway"


class ESPServices(unittest.TestCase):
    def test_802154_stack_and_ble_station_require_their_radios(self):
        for target in ("esp32c5-idf", "esp32c6-idf", "esp32h2-idf"):
            with self.subTest(target=target):
                plan, _ = resolve(PRODUCT / "thread.json", ROOT, target=target)
                self.assertIn("openthread", plan["esp_idf"]["components"]["main"]["priv_requires"])
        plan, _ = resolve(PRODUCT / "provision.json", ROOT)
        self.assertLessEqual({"bt", "esp_wifi", "wifi_provisioning", "protocomm"},
                             set(plan["esp_idf"]["components"]["main"]["priv_requires"]))
        for project, target, missing in (
                ("thread", "esp32-idf", "ieee802154"),
                ("provision", "esp32s2-idf", "ble"),
                ("provision", "esp32h2-idf", "wifi"),
                ("ethernet", "esp32-idf", "board_id")):
            with self.subTest(project=project, target=target), self.assertRaisesRegex(ValueError, missing):
                resolve(PRODUCT / (project + ".json"), ROOT, target=target)

    def test_real_p4_mac_driver_has_one_hardware_owner(self):
        plan, _ = resolve(PRODUCT / "ethernet.json", ROOT)
        device = plan["device_bindings"]["instances"]["lan"]
        self.assertEqual(device["provider"], "esp-idf.emac")
        self.assertEqual(device["binding"]["values"], [0, 28, 29, 30, 31, 34, 35, 49, 50, 51, 52])
        for key in ("irq.EMAC0", "emac.EMAC0"):
            self.assertEqual(plan["resource_assignments"][key], {"owner": "lan"})
        self.assertIn("esp_eth", plan["esp_idf"]["components"]["xp_esp_idf_emac"]["priv_requires"])

    def test_shared_gateway_source_selected_in_every_real_project(self):
        shared = "project/gateway/gateway.c"
        identity = sha256((PRODUCT / "gateway/gateway.c").read_bytes()).hexdigest()
        for target in ("host", "esp32-idf", "esp32s2-idf", "esp32s3-idf55", "esp32c2-idf",
                       "esp32c3-idf", "esp32c5-idf", "esp32c6-idf", "esp32h2-idf", "esp32p4-idf"):
            with self.subTest(target=target):
                project = "host.json" if target == "host" else "project.json"
                plan, _ = resolve(PRODUCT / project, ROOT, target=target)
                self.assertEqual(plan["inputs"][shared], identity)
                self.assertIn(shared, plan["sources"])
                if target != "host":
                    components = plan["esp_idf"]["components"]
                    self.assertIn(shared, components["xp_robot_gateway"]["sources"])
                    self.assertIn("mqtt", components["xp_esp_idf_network"]["priv_requires"])
