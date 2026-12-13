from hashlib import sha256
import json
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

from engineering.release import release_matrix


class ReleaseMatrixTests(unittest.TestCase):
    def test_esp_native_inventory_binds_bootloader_and_keeps_legacy_separate(self):
        target = "esp32s3-idf"
        legacy = {"app.bin", "app.elf", "link.map", "composition.json", *release_matrix.RECORDS,
                  "bootloader.bin", "partition-table.bin", "flasher_args.json"}
        current = legacy | {"sdkconfig", "flash-plan.json", "bootloader.elf", "bootloader.map"}

        def inventory(names):
            files = {name: sha256(name.encode()).hexdigest() for name in names}
            manifest = release_matrix.encoded({"format": release_matrix.IMAGE_FORMAT, "files": files})
            return files | {"manifest.json": sha256(manifest).hexdigest()}

        validate = release_matrix.validate_native_inventory
        validate(target, inventory(legacy), legacy=True)
        validate(target, inventory(current))
        for bad in (legacy, current - {"bootloader.elf"}, current - {"bootloader.map"}, current | {"unexpected"}):
            with self.subTest(files=bad), self.assertRaisesRegex(ValueError, "incomplete native image inventory"):
                validate(target, inventory(bad))
        with self.assertRaisesRegex(ValueError, "incomplete native image inventory"):
            validate(target, inventory(current), legacy=True)
        with self.assertRaisesRegex(ValueError, "manifest mismatch"):
            validate(target, inventory(current) | {"bootloader.map": "0" * 64})
        validate(target, inventory(current))

    @unittest.skipUnless(shutil.which("gcc"), "requires GCC")
    def test_host_inventory_identifies_the_image_and_manifest_that_ran(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            with patch.object(release_matrix, "TARGETS", release_matrix.TARGETS[:1]):
                result = release_matrix.run(work / "evidence", artifacts=work / "images")

            image = work / "images/host"
            manifest = json.loads((image / "manifest.json").read_bytes())
            digests = {member.name: sha256(member.read_bytes()).hexdigest() for member in image.iterdir()}
            self.assertEqual(result["targets"]["host"]["artifact_sha256"], digests)
            self.assertEqual(manifest["files"]["test-result.json"], digests["test-result.json"])
            self.assertEqual((work / "evidence/host/test-result.json").read_bytes(),
                             (image / "test-result.json").read_bytes())

            stale_manifest = dict(manifest, files={key: value for key, value in manifest["files"].items()
                                                   if key != "test-result.json"})
            digests["manifest.json"] = sha256(release_matrix.encoded(stale_manifest)).hexdigest()
            with self.assertRaisesRegex(ValueError, "tested image manifest mismatch"):
                release_matrix.validate_tested_inventory("host", digests, "app.elf")
