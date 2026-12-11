import hashlib
import json
from pathlib import Path
import tempfile
import unittest
import zipfile

from engineering.history.product import ROOT, hex_span, package


class ProductTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)
        self.zip = self.path / "firmware.zip"
        self.config = json.loads((ROOT / "examples/product.json").read_text())
        self.board = self.config["targets"][0]
        self.image = self.board["images"][0]

    def pack(self):
        document = self.path / "product.json"
        document.write_text(json.dumps(self.config))
        return package(document, ROOT, self.zip)

    def test_verified_members_and_deterministic_order(self):
        initial = self.pack()
        with zipfile.ZipFile(self.zip) as archive:
            index = json.loads(archive.read("product.json"))
            self.assertEqual(archive.testzip(), None)
            for target in index["targets"]:
                image = target["images"][0]
                data = archive.read(image["file"])
                self.assertEqual(hashlib.sha256(data).hexdigest(), image["sha256"])
                self.assertGreater(image["loaded_octets"], 0)
                self.assertLessEqual(image["end_exclusive"], target["slots"][0]["start"]
                                     + target["slots"][0]["size"])
        self.config["targets"].reverse()
        self.assertEqual(self.pack(), initial)

    def test_digest_failure_keeps_previous_package(self):
        digest = self.pack()
        self.image["sha256"] = "0" * 64
        with self.assertRaisesRegex(ValueError, "digest mismatch"):
            self.pack()
        self.assertEqual(hashlib.sha256(self.zip.read_bytes()).hexdigest(), digest)

    def test_board_revision(self):
        self.board["revision"] = "rev-unknown"
        with self.assertRaisesRegex(ValueError, "unregistered"):
            self.pack()

    def test_role(self):
        self.image["role"] = "boot"
        with self.assertRaisesRegex(ValueError, "unsupported image role"):
            self.pack()

    def test_cross_device_substitution(self):
        self.image.update(self.config["targets"][1]["images"][0])
        with self.assertRaisesRegex(ValueError, "image not registered"):
            self.pack()

    def test_slot_overlap(self):
        self.board["slots"].append({"id": "settings", "start": 32760, "size": 8})
        with self.assertRaisesRegex(ValueError, "overlapping slots"):
            self.pack()

    def test_slot_outside_flash(self):
        self.board["slots"][0]["size"] += 1
        with self.assertRaisesRegex(ValueError, "outside flash"):
            self.pack()

    def test_truncated_partition(self):
        self.board["slots"][0]["size"] = 128
        with self.assertRaisesRegex(ValueError, "image outside slot"):
            self.pack()

    def test_relative_path(self):
        for path in ["../firmware", "/outside", "engineering/records/../firmware"]:
            with self.subTest(path=path):
                self.image["file"] = path
                with self.assertRaisesRegex(ValueError, "relative image path"):
                    self.pack()

    def test_incomplete_product(self):
        self.config["targets"].pop()
        with self.assertRaisesRegex(ValueError, "incomplete or unknown"):
            self.pack()

    def native_target(self):
        self.config = json.loads((ROOT / "examples/product-three-node.json").read_text())
        return self.config["targets"][2]

    def test_three_boards_five_image_roles(self):
        gateway = self.native_target()
        original = self.pack()
        gateway["images"].reverse()
        self.assertEqual(self.pack(), original)
        with zipfile.ZipFile(self.zip) as archive:
            product = json.loads(archive.read("product.json"))
            self.assertEqual(sum(len(t["images"]) for t in product["targets"]), 5)
            self.assertEqual(archive.testzip(), None)
            for target in product["targets"]:
                for image in target["images"]:
                    self.assertEqual(hashlib.sha256(archive.read(image["file"])).hexdigest(), image["sha256"])
            native = next(t for t in product["targets"] if t["id"] == "gateway")
            self.assertEqual(native["images"][0]["start"], 0x10000)
            args = json.loads(archive.read(native["original_flasher_args"]["file"]))
            self.assertEqual(args["flash_settings"]["flash_size"], "2MB")

    def test_idf_reserved_partition_mismatch(self):
        target = self.native_target()
        next(slot for slot in target["slots"] if slot["id"] == "factory")["size"] -= 1
        with self.assertRaisesRegex(ValueError, "differs from IDF"):
            self.pack()

    def test_incomplete_native_images(self):
        target = self.native_target()
        target["images"].pop()
        with self.assertRaisesRegex(ValueError, "missing registered image roles"):
            self.pack()

    def test_hex_checksums_and_repeated_record(self):
        data = b":020000001122CB\n"
        end = b":00000001FF\n"
        self.assertEqual(hex_span(data + end), (0, 2, 2))
        for malformed in [data.replace(b"CB", b"CA") + end, data * 2 + end, data, end + data]:
            with self.assertRaises(ValueError):
                hex_span(malformed)


if __name__ == "__main__":
    unittest.main()
