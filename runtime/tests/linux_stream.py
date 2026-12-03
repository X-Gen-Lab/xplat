"""Exercise the nonblocking Linux pipe adapter and its poll loop."""
import json
from pathlib import Path
import subprocess
import sys

VECTORS = Path(__file__).resolve().parents[2] / "tests/vectors/link-v1.json"


def main():
    cases = json.loads(VECTORS.read_bytes())["vectors"]
    exe = Path(sys.argv[1]).resolve()
    stream = b"".join(bytes.fromhex(case["wire"]) for case in cases)
    expected = b"".join(bytes.fromhex(case["wire"]) for case in cases if case["payload"] is not None)
    # The stream exceeds typical pipe capacity. communicate() drains output and
    # feeds input concurrently; the adapter must finish partial writes before EOF.
    count = 4000
    capture = subprocess.run([exe], input=stream * count, capture_output=True, timeout=10, check=True)
    if capture.stdout != expected * count:
        raise SystemExit("pipe replay mismatch")
    print(f"PASS poll loop with nonblocking pipes: {len(cases)} vectors x {count}, "
          f"{len(capture.stdout)} output octets and clean EOF")


if __name__ == "__main__":
    main()
