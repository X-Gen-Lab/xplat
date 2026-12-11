"""Exercise the native SDK Python archive collector without contacting a registry."""
from hashlib import sha256
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / "engineering/ci/ci/native-python-inputs.py"


class NativePythonInputsTests(unittest.TestCase):
    def test_offline_archive_hash_and_missing_input_fail_before_caching(self):
        with tempfile.TemporaryDirectory() as work:
            cache = Path(work) / "cache"
            mirror = Path(work) / "mirror with spaces"
            mirror.mkdir()
            lock = Path(work) / "sdk.txt"
            data = b"test archive for the SDK fixture"
            digest = sha256(data).hexdigest()
            name = "fixture-1.0.tar.gz"
            lock.write_text(f"fixture==1.0 --hash=sha256:{digest} # https://files.pythonhosted.org/packages/{name}\n")
            env = dict(os.environ, PIP_NO_INDEX="1", PIP_FIND_LINKS=mirror.as_uri())

            def collect():
                return subprocess.run([sys.executable, "-I", SCRIPT, "--cache", cache, lock], env=env,
                                      capture_output=True, text=True)

            missing = collect()
            self.assertNotEqual(missing.returncode, 0)
            self.assertIn("missing pinned archive in offline cache", missing.stderr)
            (mirror / name).write_bytes(b"incomplete fixture")
            changed = collect()
            self.assertNotEqual(changed.returncode, 0)
            self.assertIn("SHA-256 differs", changed.stderr)
            self.assertEqual(list(cache.iterdir()), [])

            (mirror / name).write_bytes(data)
            restored = collect()
            self.assertEqual(restored.returncode, 0, restored.stderr)
            self.assertEqual((cache / name).read_bytes(), data)
            (mirror / name).unlink()
            self.assertEqual(collect().returncode, 0)
            (cache / name).write_bytes(b"partial cache entry")
            self.assertIn("SHA-256 differs", collect().stderr)
