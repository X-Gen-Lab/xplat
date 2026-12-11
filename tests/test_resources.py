import copy
import json
from pathlib import Path
import tempfile
import unittest
import zipfile

from engineering.history.product import package
from engineering.scripts import resources

ROOT = Path(__file__).resolve().parents[1]


class BoardResourceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.directory = Path(self.tmp.name)
        self.plan = json.loads((ROOT / "examples/board-resources.json").read_text())
        self.g4 = next(row for row in self.plan["instances"] if row["id"] == "controller")

    def write_plan(self):
        path = self.directory / "plan.json"
        path.write_text(json.dumps(self.plan))
        return path

    def resolve(self):
        return resources.resolve(self.write_plan())

    def add_claim(self, resource, owner, **kwargs):
        self.g4["claims"].append(dict(resource=resource, owner=owner, **kwargs))

    def test_routed_pins_and_per_instance_namespaces(self):
        duplicate = copy.deepcopy(self.g4)
        duplicate["id"] = "spare"
        self.plan["instances"].append(duplicate)
        report = self.resolve()
        for node in ("controller", "spare"):
            resolved = report["instances"][node]["resources"]
            for resource in ("uart.USART2", "gpio.PA2", "gpio.PA3"):
                self.assertEqual(resolved[resource]["owner"], "transport")

    def test_duplicate_pin_and_dma_name_both_owners(self):
        self.add_claim("gpio.PA2", "display")
        with self.assertRaisesRegex(ValueError, "controller.*gpio.PA2.*transport.*display"):
            self.resolve()
        self.g4["claims"].pop()
        self.add_claim("dma.DMA1_CH1", "adc")
        self.add_claim("dma.DMA1_CH1", "spi")
        with self.assertRaisesRegex(ValueError, "DMA1_CH1.*adc.*spi"):
            self.resolve()

    def test_timer_base_shared_only_with_equal_frequency_and_distinct_channels(self):
        self.add_claim("timer.TIM1.CH1", "left", frequency_hz=1000)
        self.add_claim("timer.TIM1.CH2", "right", frequency_hz=1000)
        self.resolve()
        self.g4["claims"][-1]["frequency_hz"] = 2000
        with self.assertRaisesRegex(ValueError, "TIM1.*1000.*2000"):
            self.resolve()
        self.g4["claims"][-1].update(resource="timer.TIM1.CH1", frequency_hz=1000)
        with self.assertRaisesRegex(ValueError, "CH1.*left.*right"):
            self.resolve()

    def test_timer_parent_excludes_children_in_both_orders(self):
        self.add_claim("timer.TIM1", "clock")
        self.add_claim("timer.TIM1.CH1", "motor", frequency_hz=40)
        for _ in range(2):
            with self.assertRaisesRegex(ValueError, "controller.*timer.TIM1"):
                self.resolve()
            self.g4["claims"].reverse()

    def test_whole_timer_with_no_compare_channels(self):
        self.add_claim("timer.SYSTICK", "scheduler")
        assigned = self.resolve()["instances"]["controller"]["resources"]
        self.assertEqual(assigned["timer.SYSTICK"], {"owner": "scheduler"})
        self.add_claim("timer.SYSTICK.CH1", "motor", frequency_hz=1000)
        with self.assertRaisesRegex(ValueError, "unknown resource timer.SYSTICK.CH1"):
            self.resolve()

    def test_rejects_unknown_revision_resource_and_invalid_frequency(self):
        self.g4["revision"] = "unregistered"
        with self.assertRaisesRegex(ValueError, "unregistered"):
            self.resolve()
        self.g4["revision"] = "contract-v1"
        self.add_claim("dma.unknown", "motor")
        with self.assertRaisesRegex(ValueError, "unknown resource"):
            self.resolve()
        for invalid in (True, -4, 0):
            self.g4["claims"][-1] = {"resource": "timer.TIM1.CH1", "owner": "motor", "frequency_hz": invalid}
            with self.assertRaisesRegex(ValueError, "frequency_hz"):
                self.resolve()

    def test_reference_images_require_link_route_owned_by_transport(self):
        product = ROOT / "examples/product-three-node.json"
        output = self.directory / "product.zip"
        self.add_claim("dma.DMA1_CH1", "adc")
        package(product, ROOT, output, resource_plan=self.write_plan())
        previous = output.read_bytes()
        for node in self.plan["instances"]:
            with self.subTest(node=node["id"]):
                link = node["claims"][0]
                link["owner"] = "display"
                with self.assertRaisesRegex(ValueError, f"{node['id']}.*route.link.*transport"):
                    package(product, ROOT, output, resource_plan=self.write_plan())
                link["owner"] = "transport"
        self.g4["claims"] = [{"resource": "gpio.PA2", "owner": "display"}]
        with self.assertRaisesRegex(ValueError, "controller.*route.link.*transport"):
            package(product, ROOT, output, resource_plan=self.write_plan())
        self.assertEqual(output.read_bytes(), previous)

    def test_product_accepts_matching_scope_and_preserves_last_good_archive_on_error(self):
        product = ROOT / "examples/product-three-node.json"
        output = self.directory / "product.zip"
        package(product, ROOT, output, resource_plan=self.write_plan())
        previous = output.read_bytes()
        with zipfile.ZipFile(output) as archive:
            reported = json.loads(archive.read("provenance/resources.json"))
            self.assertEqual(reported, self.resolve())
        self.g4["id"] = "different-board"
        with self.assertRaisesRegex(ValueError, "resource plan.*identit"):
            package(product, ROOT, output, resource_plan=self.write_plan())
        self.assertEqual(output.read_bytes(), previous)
