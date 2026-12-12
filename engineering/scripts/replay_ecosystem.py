#!/usr/bin/env python3
"""Restore a locked external consumer offline, execute it, and authenticate its G4 firmware."""
import argparse
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

if not __package__:
    checkout = Path(__file__).resolve().parents[2]
    sys.path[:0] = [str(checkout), str(checkout / "host/src")]

from engineering.scripts import ecosystem
from xplat_engine.catalog import registry

ROOT = Path(__file__).resolve().parents[2]


def replay(cache, work):
    consumer = work / "consumer"
    shutil.copytree(ROOT / "examples/ecosystem", consumer)
    registry.restore(cache, consumer / "components.lock", consumer / "vendor")
    cli = [sys.executable, ROOT / "xplat.py"]
    for args in (["configure"], ["test", "--locked"]):
        subprocess.run([*cli, *args], check=True, cwd=consumer)
    image = consumer / "build/host/current/app.elf"
    symbols = subprocess.check_output(["nm", "-g", "--defined-only", image], text=True)
    names = {line.split()[-1] for line in symbols.splitlines() if line.strip()}
    required = {"nx_crc_update", "xlink_compact_encode", "xplat_checksum_crc16_update", "xplat_velocity_decode"}
    if not required <= names:
        raise ValueError(f"missing consumer symbols: {sorted(required - names)}")
    receipts = {}
    source = ROOT / "engineering/records/g474boot"
    public = source / "test-public.sec1"
    for name in ("app", "recovery"):
        receipt = work / (name + ".receipt.json")
        receipts[name] = ecosystem.verify_image(consumer / "vendor", source / (name + ".ufi"), public, receipt)
    damaged = bytearray((source / "app.ufi").read_bytes())
    damaged[-1] ^= 1
    modified = work / "damaged.ufi"
    modified.write_bytes(damaged)
    last_good = (work / "app.receipt.json").read_bytes()
    try:
        ecosystem.verify_image(consumer / "vendor", modified, public, work / "app.receipt.json")
    except ValueError as error:
        if "payload digest mismatch" not in str(error):
            raise
    else:
        raise ValueError("changed UFI1 payload accepted")
    if last_good != (work / "app.receipt.json").read_bytes():
        raise ValueError("failed verification replaced the accepted receipt")
    print(json.dumps({"schema": 1, "consumer_elf": ecosystem.file_hash(image), "symbols": sorted(required),
                      "execution": "Linux x86-64", "receipts": receipts}, sort_keys=True))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--registry", type=Path, required=True)
    parser.add_argument("--work", type=Path, help="new directory to retain output (default: temporary)")
    args = parser.parse_args()
    if args.work is None:
        with tempfile.TemporaryDirectory() as work:
            replay(args.registry.resolve(), Path(work))
    else:
        args.work.mkdir(parents=True)
        replay(args.registry.resolve(), args.work.resolve())


if __name__ == "__main__":
    main()
