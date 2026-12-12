"""Replay the fixed protocol corpus through the freestanding C implementation."""
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
VECTORS = ROOT / "tests/vectors/link-v1.json"


class LinkGoldenVectors(unittest.TestCase):
    def test_host_vectors(self):
        raw = VECTORS.read_bytes()
        suite = json.loads(raw)
        self.assertEqual(suite["schema"], 1)
        vectors = suite["vectors"]
        self.assertEqual(len(set(v["id"] for v in vectors)), 5)
        self.assertEqual(len(vectors), 5)
        stream = bytearray()
        expected = []
        with tempfile.TemporaryDirectory() as scratch:
            runner = Path(scratch) / "golden"
            subprocess.run(["gcc", "-std=c99", "-Os", "-Wall", "-Wextra", "-Werror",
                            "-I", ROOT / "platform/components/adapters/link-v1/include",
                            "-I", ROOT / "platform/components/foundation.crc16/include", ROOT / "platform/components/adapters/link-v1/src/xplat_link.c",
                            ROOT / "tests/golden_host.c", "-o", runner], check=True)
            print("vector_set_sha256", hashlib.sha256(raw).hexdigest())
            for vector in vectors:
                with self.subTest(vector=vector["id"]):
                    wire = bytes.fromhex(vector["wire"])
                    payload = vector["payload"]
                    event = ("BAD_FRAME" if payload is None else
                             f"FRAME {bytes.fromhex(payload).hex()} {wire.hex()}")
                    received = subprocess.check_output([runner], input=wire).decode().splitlines()
                    self.assertEqual(received, [event])
                    print(f"{vector['id']} PASS {event}")
                    stream.extend(wire)
                    expected.append(event)
            received = subprocess.check_output([runner], input=stream).decode().splitlines()
            self.assertEqual(received, expected)
            print("continuous_stream PASS")


if __name__ == "__main__":
    unittest.main()
