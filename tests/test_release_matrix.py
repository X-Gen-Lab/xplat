from hashlib import sha256
import json
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

from engineering.release import release_matrix


class ReleaseMatrixTests(unittest.TestCase):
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
            self.assertEqual((work / "engineering/records/host/test-result.json").read_bytes(),
                             (image / "test-result.json").read_bytes())

            stale_manifest = dict(manifest, files={key: value for key, value in manifest["files"].items()
                                                   if key != "test-result.json"})
            digests["manifest.json"] = sha256(release_matrix.encoded(stale_manifest)).hexdigest()
            with self.assertRaisesRegex(ValueError, "tested image manifest mismatch"):
                release_matrix.validate_tested_inventory("host", digests, "app.elf")
