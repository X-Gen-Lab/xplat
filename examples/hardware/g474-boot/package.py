"""Write an offline engineering handoff from the verified public test artifacts."""
import argparse
import gzip
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import zipfile

from build import load_segments, run, update_layouts
from sources import unpack

ROOT = Path(__file__).resolve().parents[3]
ARCHIVE_FILES = ("boot.bin", "app.ufi", "recovery.ufi", "test-public.sec1", "model.txt",
                 "records.json")


def package(destination, products):
    records = json.loads((products / "records.json").read_bytes())
    commit = subprocess.check_output(["git", "-C", ROOT, "rev-parse", "HEAD"], text=True).strip()
    content = {}
    for name in (*ARCHIVE_FILES, *(f"{name}.{ext}.gz" for name in ("boot", "app", "recovery")
                                   for ext in ("map", "elf"))):
        raw = (products / name).read_bytes()
        expected = records["sha256"].get(name)
        if name != "records.json" and hashlib.sha256(raw).hexdigest() != expected:
            raise ValueError(f"input identity differs from archive record: {name}")
        key = name.removesuffix(".gz")
        content[key] = gzip.decompress(raw) if name.endswith(".gz") else raw
    profile = next(p for p in update_layouts.load()["profiles"] if p["id"] == update_layouts.G4)
    layout = update_layouts.validate(profile)
    if (records["board"] != profile["board"] or records["primary_payload_address"] != layout["vector_start"]
            or records["envelope_bytes"] != layout["header_bytes"]):
        raise ValueError("product disagrees with reviewed update geometry")
    with tempfile.TemporaryDirectory() as tmp:
        unpack(Path(tmp))
        for role in ("app", "recovery"):
            subprocess.run([sys.executable, Path(tmp) / "tools/uff_image.py", "verify",
                            "--input", products / (role + ".ufi"), "--public", products / "test-public.sec1"],
                           check=True)
    for role in ("boot", "app", "recovery"):
        if role == "boot":
            address = profile["flash_base"]
            payload = content["boot.bin"]
        else:
            address = records["primary_payload_address"]
            payload = content[role + ".ufi"][records["envelope_bytes"]:]
            update_layouts.check_image(profile, len(payload), records["envelope_bytes"])
        load_segments(content[role + ".elf"], address, payload)
    content["renode.txt"] = subprocess.check_output(
        [sys.executable, Path(__file__).with_name("check_renode.py"), products / "boot.elf.gz"])
    content["toolchain.txt"] = (records["arm_gcc"] + "\n").encode()
    for name in ("platform/hardware/update-layouts.json", "examples/hardware/g474-boot/README.md",
                 "examples/hardware/g474-boot/sources.lock.json", "licenses/Universal-Boot-MIT.txt",
                 "licenses/BearSSL-MIT.txt", "licenses/GCC-runtime-exception.txt", "licenses/GPL-3.txt"):
        content[name] = (ROOT / name).read_bytes()
    content["README.txt"] = (
        "XPlat G474 development update kit; physical HIL: not_executed.\n"
        f"Source checkout: {commit}\n"
        "See examples/hardware/g474-boot/README.md for wiring, target identity, file roles, rebuild and validation.\n"
        "boot.bin is the independent boot image. app.ufi and recovery.ufi require the included test "
        "public root. No production signing authority is included.\n"
        "ELF/map files in this ZIP are uncompressed. SHA256SUMS covers the supplied files; "
        "records.json additionally refers to the gzip files of this development build.\n"
        "Verify from the unpacked root: sha256sum -c SHA256SUMS\n").encode()
    content["SHA256SUMS"] = "".join(f"{hashlib.sha256(raw).hexdigest()}  {name}\n"
                                     for name, raw in sorted(content.items())).encode()
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=destination.parent, delete=False) as temp:
        path = Path(temp.name)
    try:
        with zipfile.ZipFile(path, "w") as z:
            for name, raw in sorted(content.items()):
                entry = zipfile.ZipInfo(name, (1980, 1, 1, 0, 0, 0))
                entry.compress_type = zipfile.ZIP_DEFLATED
                entry.external_attr = 0o100644 << 16
                z.writestr(entry, raw)
        os.replace(path, destination)
    finally:
        path.unlink(missing_ok=True)
    print(hashlib.sha256(destination.read_bytes()).hexdigest(), destination)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--products", type=Path, help="reuse a complete build.py products directory")
    args = parser.parse_args()
    if args.products:
        package(args.output, args.products)
    else:
        with tempfile.TemporaryDirectory() as tmp:
            run(Path(tmp), None)
            package(args.output, Path(tmp) / "products")
