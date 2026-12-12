"""Write an offline engineering handoff from the verified public test artifacts."""
import argparse
import gzip
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
import zipfile


ROOT = Path(__file__).resolve().parents[3]
EVIDENCE = ROOT / "engineering/records/g474boot"
ARCHIVE_FILES = ("boot.bin", "app.ufi", "recovery.ufi", "test-public.sec1", "model.txt",
                 "renode.txt", "toolchain.txt", "records.json")


def package(destination):
    records = json.loads((EVIDENCE / "records.json").read_bytes())
    commit = subprocess.check_output(["git", "-C", ROOT, "rev-parse", "HEAD"], text=True).strip()
    content = {}
    for name in (*ARCHIVE_FILES, *(f"{name}.{ext}.gz" for name in ("boot", "app", "recovery")
                                   for ext in ("map", "elf"))):
        raw = (EVIDENCE / name).read_bytes()
        expected = records["sha256"].get(name)
        if name not in {"records.json", "renode.txt", "toolchain.txt"} and hashlib.sha256(raw).hexdigest() != expected:
            raise ValueError(f"input identity differs from archive record: {name}")
        key = name.removesuffix(".gz")
        content[key] = gzip.decompress(raw) if name.endswith(".gz") else raw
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
        "records.json additionally refers to the gzip files in the source checkout.\n"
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
    package(parser.parse_args().output)
