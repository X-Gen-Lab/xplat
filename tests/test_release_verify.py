import hashlib
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


VERIFY = Path(__file__).resolve().parents[1] / "engineering/release/verify_release.py"


class ReleaseVerificationTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.work = Path(directory.name)
        self.package = self.work / "release file.bin"
        self.signature = self.work / "release.sig"
        self.package.write_bytes(b"reference release\n")
        self.trusted = self.key_pair("release")
        self.pin = self.fingerprint(self.trusted)
        self.sign("release")

    def openssl(self, *args):
        return subprocess.run(["openssl", *args], cwd=self.work, capture_output=True, check=True).stdout

    def key_pair(self, name):
        self.openssl("genpkey", "-algorithm", "Ed25519", "-out", name + ".key")
        self.openssl("pkey", "-in", name + ".key", "-pubout", "-out", name + ".pub")
        return self.work / (name + ".pub")

    def fingerprint(self, key):
        return hashlib.sha256(self.openssl("pkey", "-pubin", "-in", str(key), "-outform", "DER")).hexdigest()

    def sign(self, name):
        self.openssl("pkeyutl", "-sign", "-rawin", "-inkey", name + ".key",
                     "-in", str(self.package), "-out", str(self.signature))

    def run_verifier(self):
        return subprocess.run(
            [sys.executable, str(VERIFY), str(self.package), str(self.signature),
             "--trusted-key", str(self.trusted), "--key-sha256", self.pin], capture_output=True,
        ).returncode

    def test_pinned_key_accepts_release(self):
        self.assertEqual(self.run_verifier(), 0)

    def test_changed_package_rejected(self):
        self.package.write_bytes(b"altered release\n")
        self.assertNotEqual(self.run_verifier(), 0)

    def test_changed_signature_rejected(self):
        signature = bytearray(self.signature.read_bytes())
        signature[0] ^= 1
        self.signature.write_bytes(signature)
        self.assertNotEqual(self.run_verifier(), 0)

    def test_wrong_key_rejected_even_with_its_own_pin(self):
        self.trusted = self.key_pair("different")
        self.pin = self.fingerprint(self.trusted)
        self.assertNotEqual(self.run_verifier(), 0)

    def test_replacement_signer_and_key_fail_original_pin(self):
        self.trusted = self.key_pair("replacement")
        self.sign("replacement")
        self.assertNotEqual(self.run_verifier(), 0)


if __name__ == "__main__":
    unittest.main()
