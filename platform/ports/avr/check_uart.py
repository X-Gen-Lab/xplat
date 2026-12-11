"""Replay the common wire-vector corpus through the ATmega328P USART0 model."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[3]


def run(sim, elf, vectors):
    corpus = vectors.read_bytes()
    suite = json.loads(corpus)
    if suite["schema"] != 1 or not suite["vectors"]:
        raise ValueError("expected a nonempty schema 1 corpus")

    records = bytearray()
    expected = {}
    for item in suite["vectors"]:
        name = item["id"]
        wire = bytes.fromhex(item["wire"])
        if not isinstance(name, str) or not name or name in expected or not 1 <= len(wire) <= 518:
            raise ValueError(f"invalid vector {name!r}")
        if item["payload"] is not None and len(bytes.fromhex(item["payload"])) > 16:
            raise ValueError(f"{name}: valid payload exceeds the target's 16-octet capacity")
        expected[name] = wire if item["payload"] is not None else b""
        records.extend(len(wire).to_bytes(2, "big"))
        records.extend(wire)

    output = subprocess.check_output([sim.resolve(), elf.resolve(), "--replay"],
                                     input=records, timeout=30).decode()
    actual = [bytes.fromhex(line.removeprefix("capture ")) for line in output.splitlines()
              if line.startswith("capture ")]
    if len(actual) != len(expected):
        raise ValueError(f"captured {len(actual)} exchanges, expected {len(expected)}")
    print(f"vector_set_sha256 {hashlib.sha256(corpus).hexdigest()}")
    print(f"elf_sha256 {hashlib.sha256(elf.read_bytes()).hexdigest()}")
    for (name, want), received in zip(expected.items(), actual):
        if received != want:
            raise ValueError(f"{name}: expected {want.hex()}, received {received.hex()}")
        print(f"{name} PASS {len(received)} octets [{received.hex(' ')}]")
    print("continuous_session PASS")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sim", type=Path, required=True)
    parser.add_argument("--elf", type=Path, default=ROOT / "engineering/records/avr/link-echo.elf")
    parser.add_argument("--vectors", type=Path, default=ROOT / "tests/vectors/link-v1.json")
    args = parser.parse_args()
    run(args.sim, args.elf, args.vectors)
