import copy
from pathlib import Path
import tempfile
import unittest

from engineering.governance import update_layouts as layout


class UpdateLayoutTests(unittest.TestCase):
    def setUp(self):
        self.profiles = layout.load()["profiles"]
        self.g4, self.s3 = [copy.deepcopy(p) for p in self.profiles]

    def region(self, board, name):
        return next(item for item in board["regions"] if item["name"] == name)

    def test_selected_layouts_and_image_overhead(self):
        self.assertEqual(layout.validate(self.g4)["app_start"], 0x08010000)
        self.assertEqual(layout.validate(self.g4)["vector_start"], 0x08010200)
        self.assertEqual(layout.validate(self.g4)["max_payload_bytes"], 212480)
        report = layout.validate(self.s3)
        self.assertEqual(report["app_start"], 0x10000)
        self.assertEqual(report["slot_bytes"], 0xf0000)
        self.assertEqual(self.region(self.g4, "meta-b")["start"], 0x08078800)
        self.assertEqual(layout.check_image(self.g4, 0x34000), 0x34000)
        self.assertEqual(layout.check_image(self.g4, 0x33e00, 512), 0x34000)
        for size, extra in ((0, 0), (0x34000, 1), (1, -1), (True, 3), (0x33f00, 256), (0x33e01, 512), (1024, 0)):
            with self.assertRaises(ValueError):
                layout.check_image(self.g4, size, extra)

    def test_boundary_gap_overlap_and_erase_alignment(self):
        for delta in (-2048, 2048, 1):
            changed = copy.deepcopy(self.g4)
            self.region(changed, "app")["start"] += delta
            with self.assertRaises(ValueError):
                layout.validate(changed)

    def test_wrong_geometry_and_omitted_journal_rejected(self):
        self.g4["erase_bytes"] = 4096
        with self.assertRaises(ValueError):
            layout.validate(self.g4)
        self.s3["regions"] = [r for r in self.s3["regions"] if r["name"] != "otadata"]
        with self.assertRaises(ValueError):
            layout.validate(self.s3)

    def test_reject_coupled_flash_slices_and_shifted_vector(self):
        self.region(self.g4, "meta-a")["size"] = 1024
        with self.assertRaises(ValueError):
            layout.validate(self.g4)
        self.region(self.s3, "ota-1")["start"] += 4096
        with self.assertRaises(ValueError):
            layout.validate(self.s3)

    def test_native_idf_partitions_require_exact_offsets_and_subtypes(self):
        table = layout.idf_csv(self.s3)
        self.assertIn("ota_1,app,ota_1,0x100000,0xf0000,", table)
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "partitions.csv"
            p.write_text(table)
            layout.verify_idf(self.s3, p)
            p.write_text(table.replace("0x100000", "0x110000"))
            with self.assertRaisesRegex(ValueError, "partition"):
                layout.verify_idf(self.s3, p)
