"""Check the archived development images against the product's actual slot ABI."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
PORT = ROOT / "ports/g474boot"
EVIDENCE = ROOT / "evidence/g474boot"


class BootArtifacts(unittest.TestCase):
    def test_archived_products_and_signed_test_identities(self):
        with tempfile.TemporaryDirectory() as tmp:
            subprocess.run([sys.executable, PORT / "sources.py", "--out", tmp], check=True)
            release = json.loads((EVIDENCE / "records.json").read_bytes())
            for name, digest in release["sha256"].items():
                self.assertEqual(hashlib.sha256((EVIDENCE / name).read_bytes()).hexdigest(),
                                 digest, name)
            sys.path.insert(0, str(ROOT / "tools"))
            import update_layouts
            profile = next(p for p in update_layouts.load()["profiles"] if p["id"] == update_layouts.G4)
            geometry = update_layouts.validate(profile)
            for name, counter in [("app", 6), ("recovery", 7)]:
                image = EVIDENCE / (name + ".ufi")
                data = image.read_bytes()
                check = subprocess.run([sys.executable, Path(tmp) / "tools/uff_image.py", "verify",
                                        "--input", image, "--public", EVIDENCE / "test-public.sec1"],
                                       capture_output=True, check=True)
                info = json.loads(check.stdout)
                self.assertTrue(info["authenticated"])
                self.assertEqual(info["security_counter"], counter)
                self.assertEqual(info["link_address"], geometry["vector_start"])
                self.assertEqual(len(data), update_layouts.check_image(
                    profile, len(data) - geometry["header_bytes"], geometry["header_bytes"]))
