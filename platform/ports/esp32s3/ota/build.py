"""Build a native signed OTA diagnostic with a fresh, temporary engineering key."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def build(output):
    output.mkdir(parents=True, exist_ok=True)
    if any(output.iterdir()):
        raise ValueError("select an empty output directory to keep existing evidence")
    idf = Path(os.environ["IDF_PATH"]).resolve()
    cmd = [sys.executable, str(idf / "tools/idf.py")]
    version = subprocess.check_output(cmd + ["--version"], text=True).strip()
    if version != "ESP-IDF v5.4.2":
        raise ValueError(f"expected ESP-IDF v5.4.2, got {version}")
    record = {"idf": version, "target": "esp32s3", "flash_bytes": 2 * 1024 * 1024,
              "rollback": True, "signed_update": "RSA-3072 engineering", "stages": {}}
    work = output / "build"
    with tempfile.TemporaryDirectory() as temporary:
        key = Path(temporary) / "test-key.pem"
        subprocess.run(["openssl", "genpkey", "-algorithm", "RSA", "-pkeyopt",
                        "rsa_keygen_bits:3072", "-out", key], check=True, stderr=subprocess.DEVNULL)
        public = subprocess.check_output(["openssl", "pkey", "-in", key, "-pubout"])
        (output / "engineering-public.pem").write_bytes(public)
        public_der = subprocess.check_output(["openssl", "pkey", "-in", key, "-pubout",
                                               "-outform", "DER"])
        record["test_signer_spki_sha256"] = hashlib.sha256(public_der).hexdigest()
        keys = Path(temporary) / "key.defaults"
        keys.write_text(f'CONFIG_SECURE_BOOT_SIGNING_KEY="{key}"\n')
        candidate = ""
        for stage in ["reject", "ready", "base"]:
            command = cmd + ["-B", str(work), "-D", "IDF_TARGET=esp32s3", "-D",
                             f"SDKCONFIG={work / 'sdkconfig'}", "-D",
                             f"SDKCONFIG_DEFAULTS={HERE / 'sdkconfig.defaults'};{keys}",
                             "-D", f"XPLAT_STAGE={stage}", "-D", f"XPLAT_CANDIDATE={candidate}",
                             "reconfigure", "build"]
            subprocess.run(command, cwd=HERE, check=True)
            image = output / f"{stage}.bin"
            shutil.copyfile(work / "xplat_s3_ota.bin", image)
            if image.stat().st_size > 0xF0000:
                raise ValueError(f"{stage} exceeds the registered slot")
            record["stages"][stage] = {"size": image.stat().st_size, "sha256": digest(image)}
            candidate = str(image)
    flasher = json.loads((work / "flasher_args.json").read_bytes())
    for relative in flasher["flash_files"].values():
        target = output / "factory" / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(work / relative, target)
    shutil.copyfile(work / "flasher_args.json", output / "factory/flasher_args.json")
    partitions = output / "factory/partition_table/partition-table.bin"
    record["partition_table_sha256"] = digest(partitions)
    (output / "manifest.json").write_text(json.dumps(record, indent=2) + "\n")
    print(json.dumps(record, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    build(parser.parse_args().output.resolve())
