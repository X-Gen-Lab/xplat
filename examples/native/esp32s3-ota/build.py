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

from check import SDK_COMMITS, factory_files, read_json, sources, verify_signature

HERE = Path(__file__).resolve().parent


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def identity(key, public):
    subprocess.run(["openssl", "genpkey", "-algorithm", "RSA", "-pkeyopt",
                    "rsa_keygen_bits:3072", "-out", key], check=True, stderr=subprocess.DEVNULL)
    public.write_bytes(subprocess.check_output(["openssl", "pkey", "-in", key, "-pubout"]))
    der = subprocess.check_output(["openssl", "pkey", "-in", key, "-pubout", "-outform", "DER"])
    return hashlib.sha256(der).hexdigest()


def other_signer(payload, output, temporary):
    key = Path(temporary) / "other-key.pem"
    public = output / "other-public.pem"
    signer = identity(key, public)
    image = output / "other-ready.bin"
    subprocess.run([sys.executable, "-m", "espsecure", "sign_data", "--version", "2",
                    "--keyfile", str(key), "--output", str(image), str(payload)], check=True)
    verify_signature(public, image)
    verify_signature(output / "engineering-public.pem", image, reject=True)
    if image.read_bytes()[:-4096] != payload.read_bytes():
        raise ValueError("untrusted candidate must use the identical ready payload")
    # Only the final sector differs. Embed the SHA-256 of this exact image
    # and its signature, keeping the base application within its OTA slot.
    (output / "other-sector.bin").write_bytes(
        bytes.fromhex(digest(image)) + image.read_bytes()[-4096:])
    return {"signer_spki_sha256": signer, "sha256": digest(image)}


def build(output):
    output.mkdir(parents=True, exist_ok=True)
    if any(output.iterdir()):
        raise ValueError("select an empty output directory to keep existing evidence")
    idf = Path(os.environ["IDF_PATH"]).resolve()
    cmd = [sys.executable, str(idf / "tools/idf.py")]
    version = subprocess.check_output(cmd + ["--version"], text=True).strip()
    revision = subprocess.check_output(["git", "-C", idf, "rev-parse", "HEAD"], text=True).strip()
    if SDK_COMMITS.get(version) != revision:
        raise ValueError(f"unexpected ESP-IDF {version} {revision}")
    record = {"idf": version, "sdk_commit": revision, "target": "esp32s3", "flash_bytes": 2 * 1024 * 1024,
              "rollback": True, "signed_update": "RSA-3072 engineering", "stages": {}}
    record["source_sha256"] = sources()
    work = output / "build"
    with tempfile.TemporaryDirectory() as temporary:
        key = Path(temporary) / "test-key.pem"
        record["test_signer_spki_sha256"] = identity(key, output / "engineering-public.pem")
        keys = Path(temporary) / "key.defaults"
        keys.write_text(f'CONFIG_SECURE_BOOT_SIGNING_KEY="{key}"\n')
        candidate = ""
        for stage in ["reject", "ready", "base"]:
            command = cmd + ["-B", str(work), "-D", "IDF_TARGET=esp32s3", "-D",
                             f"SDKCONFIG={work / 'sdkconfig'}", "-D",
                             f"SDKCONFIG_DEFAULTS={HERE / 'sdkconfig.defaults'};{keys}",
                             "-D", f"XPLAT_STAGE={stage}", "-D", f"XPLAT_CANDIDATE={candidate}",
                             "-D", f"XPLAT_OTHER={output / 'other-sector.bin'}", "reconfigure"]
            subprocess.run(command, cwd=HERE, check=True)
            subprocess.run(["cmake", "--build", str(work)], cwd=HERE, check=True)
            if sources() != record["source_sha256"]:
                raise ValueError("OTA inputs changed during candidate construction")
            image = output / f"{stage}.bin"
            shutil.copyfile(work / "xplat_s3_ota.bin", image)
            if image.stat().st_size > 0xF0000:
                raise ValueError(f"{stage} exceeds the registered slot")
            payload = work / "xplat_s3_ota-unsigned.bin"
            if payload.read_bytes() != image.read_bytes()[:-4096]:
                raise ValueError(f"{stage} signing altered the IDF payload")
            verify_signature(output / "engineering-public.pem", image)
            if stage == "ready":
                record["other_ready"] = other_signer(payload, output, temporary)
            record["stages"][stage] = {"size": image.stat().st_size, "sha256": digest(image),
                                       "payload_sha256": digest(payload)}
            candidate = str(image)
    flasher = read_json(work / "flasher_args.json")
    for relative in factory_files(flasher).values():
        target = output / "factory" / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(work / relative, target)
    shutil.copyfile(work / "flasher_args.json", output / "factory/flasher_args.json")
    record["factory_sha256"] = {name: digest(output / "factory" / name)
                                for name in sorted([*flasher["flash_files"].values(), "flasher_args.json"])}
    partitions = output / "factory/partition_table/partition-table.bin"
    record["partition_table_sha256"] = digest(partitions)
    (output / "manifest.json").write_text(json.dumps(record, indent=2) + "\n")
    print(json.dumps(record, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    build(parser.parse_args().output.resolve())
