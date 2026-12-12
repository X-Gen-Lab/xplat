"""Execute the portable connectivity policy on the Linux host."""
from pathlib import Path
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[2]
MODULE = ROOT / "platform/components/connectivity"


class ConnectionTests(unittest.TestCase):
    def test_deadline_backoff_cancellation_and_stale_notifications(self):
        with tempfile.TemporaryDirectory() as tmp:
            binary = Path(tmp) / "connection"
            subprocess.run(["gcc", "-std=c99", "-pedantic", "-Wall", "-Wextra", "-Werror",
                            "-I", MODULE / "include", MODULE / "src/connection.c",
                            MODULE / "tests/lifecycle.c", "-o", binary], check=True)
            observed = subprocess.check_output([binary], text=True, timeout=5)
            self.assertIn("12 host sessions, 120000 connect / loss / retry cycles passed", observed)
            self.assertIn("late completion / cancellation passed", observed)
