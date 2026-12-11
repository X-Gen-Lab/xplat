"""Check the archived development images against the product's actual slot ABI."""
import hashlib
import json
import runpy
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
PORT = ROOT / "examples/hardware/g474-boot"
EVIDENCE = ROOT / "engineering/records/g474boot"


class ModelFixtureTests(unittest.TestCase):
    def test_reset_registers_and_uart_access_are_limited_to_boot_probe(self):
        probe = runpy.run_path(str(PORT / "check_renode.py"))
        raw = probe["FIXTURE"].read_bytes()
        permissions, flash, commands = probe["model_setup"](raw)
        self.assertEqual(permissions["shared"], {"uart.USART2": {"access": "uart-peer", "owner": "target.g474boot-reference"}})
        self.assertEqual(flash["size"], 512 * 1024)
        self.assertEqual(len(commands), 6)
        for key in ("PC", "SRAM", "FLASH_PAYLOAD"):
            bad = json.loads(raw)
            bad["reset_registers"][key] = 0
            with self.assertRaisesRegex(ValueError, "reset-register fixture"):
                probe["model_setup"](json.dumps(bad))
        bad = json.loads(raw)
        bad["reset_registers"]["FLASH_SIZE_KIB"] = 256
        with self.assertRaisesRegex(ValueError, "flash size differs"):
            probe["model_setup"](json.dumps(bad))
        bad = json.loads(raw)
        bad["test"]["fixture"]["shared"]["uart.USART2"] = "observe"
        with self.assertRaisesRegex(ValueError, "missing uart-peer"):
            probe["model_setup"](json.dumps(bad))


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
