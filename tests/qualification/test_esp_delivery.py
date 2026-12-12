"""Archive and two-workspace identity gates specific to the ESP technical supplement."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from engineering.release.esp_delivery import archive, cold_builds, firmware_members, read_zip, sha, targets


class ESPDelivery(unittest.TestCase):
    def setUp(self):
        work = TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.base = Path(work.name)

    def test_identical_root_is_not_a_second_build(self):
        with self.assertRaisesRegex(ValueError, "independent directories"):
            cold_builds(None, self.base, self.base)
        self.assertEqual(len(list(targets("family"))), 9)
        self.assertEqual(len(list(targets("gateway"))), 10)
        self.assertEqual(sum(level == "model" for _, level, _ in targets("family")), 3)

    def test_stable_archive_and_drift(self):
        image = self.base / "example/current"
        image.mkdir(parents=True)
        file = image / "input"
        file.write_bytes(b"known")
        record = {"images": {"example": {"files": {"input": sha(file.read_bytes())}}}}
        results = firmware_members(self.base, record)
        for name in ("a", "b"):
            archive(self.base / name, results)
        self.assertEqual((self.base / "a").read_bytes(), (self.base / "b").read_bytes())
        self.assertEqual(read_zip((self.base / "a").read_bytes()), {"example/input": b"known"})
        file.write_bytes(b"other")
        with self.assertRaisesRegex(ValueError, "changed after measurement"):
            firmware_members(self.base, record)
        with self.assertRaisesRegex(ValueError, "unsafe relative filename"):
            archive(self.base / "c", {"../outside": b"test"})
