"""Verify native signed update and rollback on persistent ESP32-S3 QEMU flash."""
import argparse
import binascii
import hashlib
import json
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile
import time

FLASH = 0x200000
SLOTS = {"ota_0": 0x10000, "ota_1": 0x100000}
SIZE = 0xf0000
TABLE = [("nvs", 1, 2, 0x9000, 0x5000), ("otadata", 1, 0, 0xe000, 0x2000),
         ("ota_0", 0, 16, SLOTS["ota_0"], SIZE), ("ota_1", 0, 17, SLOTS["ota_1"], SIZE)]
FACTORY_FILES = {0: "bootloader/bootloader.bin", 0x8000: "partition_table/partition-table.bin",
                 0xe000: "ota_data_initial.bin", 0x10000: "xplat_s3_ota.bin"}


def make_flash(build):
    factory = build / "factory"
    native = json.loads((factory / "flasher_args.json").read_bytes())
    manifest = json.loads((build / "manifest.json").read_bytes())
    if native["flash_settings"]["flash_size"] not in ("2MB", "keep") or manifest["flash_bytes"] != FLASH:
        raise ValueError("expected registered 2 MiB geometry")
    offsets = {int(k, 0): v for k, v in native["flash_files"].items()}
    if offsets != FACTORY_FILES or native["extra_esptool_args"]["chip"] != "esp32s3":
        raise ValueError("unrecognized native flash addresses")
    table = (factory / offsets[0x8000]).read_bytes()
    if hashlib.sha256(table).hexdigest() != manifest["partition_table_sha256"]:
        raise ValueError("native partition table digest mismatch")
    rows = []
    for off in range(0, len(table), 32):
        magic, kind, subtype, start, size, name, flags = struct.unpack_from("<HBBII16sI", table, off)
        if magic == 0xebeb:
            if hashlib.md5(table[:off]).digest() != table[off+16:off+32]:
                raise ValueError("invalid IDF partition table MD5")
            break
        if magic != 0x50aa or flags:
            raise ValueError("unexpected partition entry")
        rows.append((name.rstrip(b"\0").decode(), kind, subtype, start, size))
    else:
        raise ValueError("partition table lacks IDF checksum")
    if rows != TABLE:
        raise ValueError(f"partition layout differs: {rows}")
    for stage in ["base", "ready", "reject"]:
        data = (build / f"{stage}.bin").read_bytes()
        if (len(data) > SIZE or len(data) != manifest["stages"][stage]["size"] or
                hashlib.sha256(data).hexdigest() != manifest["stages"][stage]["sha256"]):
            raise ValueError(f"{stage} image identity or size mismatch")
    image = bytearray(b"\xff" * FLASH)
    for offset, limit in [(0, 0x8000), (0x8000, 0x9000), (0xe000, 0x10000), (0x10000, 0x100000)]:
        data = (factory / offsets[offset]).read_bytes()
        if offset == 0 and (len(data) < 4 or data[0] != 0xe9 or data[3] >> 4 != 1):
            raise ValueError("bootloader header does not declare 2 MiB")
        if len(data) > limit-offset:
            raise ValueError("factory partition overlap")
        if offset == 0x10000 and data != (build / "base.bin").read_bytes():
            raise ValueError("base image differs from factory bytes")
        image[offset:offset+len(data)] = data
    print("PASS generated native table, MD5, image sizes/identities and 2 MiB layout", flush=True)
    return bytes(image)


def wait_for_run(qemu, flash, log):
    expected = b"XP021 settled=ota_1 state=valid rejected=ota_0 state=invalid"
    cmd = [qemu, "-machine", "esp32s3", "-display", "none", "-monitor", "none",
           "-serial", f"file:{log}", "-drive", f"file={flash},if=mtd,format=raw"]
    with subprocess.Popen(cmd, stdout=subprocess.DEVNULL) as proc:
        try:
            deadline = time.monotonic() + 100
            while time.monotonic() < deadline and proc.poll() is None:
                if log.exists() and expected in log.read_bytes():
                    return
                time.sleep(0.1)
            latest = log.read_text(errors="replace")[-6000:] if log.exists() else ""
            raise RuntimeError("expected settled state missing:\n" + latest)
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()


def markers(log):
    return [line.split("XP021 ", 1)[1] for line in log.read_text(errors="replace").splitlines()
            if "XP021 " in line]


def verify_store(build, raw):
    for stage, slot in [("ready", "ota_1"), ("reject", "ota_0")]:
        signed = (build / f"{stage}.bin").read_bytes()
        if raw[SLOTS[slot]:SLOTS[slot]+len(signed)] != signed:
            raise ValueError(f"persisted {slot} differs from signed {stage} image")
    observed = {}
    for offset in [0xe000, 0xf000]:
        seq, state, crc = struct.unpack_from("<I20xII", raw, offset)
        if seq in (0, 0xffffffff) or crc != binascii.crc32(struct.pack("<I", seq), 0xffffffff):
            raise ValueError(f"invalid OTA selection entry @ {offset:#x}")
        observed[(seq-1) % 2] = state
        print(f"otadata 0x{offset:05x} seq={seq} slot=ota_{(seq-1)%2} state={state} CRC=OK")
    if observed != {0: 3, 1: 2}:
        raise ValueError(f"persisted OTA states {observed}")
    if raw[0x1f0000:] != b"\xff" * 0x10000:
        raise ValueError("reserved tail was modified")


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("build", type=Path)
    ap.add_argument("--records", type=Path, help="save both raw UART0 captures")
    ap.add_argument("--qemu", default="qemu-system-xtensa")
    args = ap.parse_args()
    print(subprocess.check_output([args.qemu, "--version"], text=True).splitlines()[0], flush=True)
    with tempfile.TemporaryDirectory() as tmp:
        flash, log = Path(tmp) / "flash.bin", Path(tmp) / "uart0.log"
        flash.write_bytes(make_flash(args.build))
        wait_for_run(args.qemu, flash, log)
        actual = markers(log)
        desc = json.loads((args.build / "manifest.json").read_bytes())["stages"]
        expected = ["boot=base slot=ota_0 state=valid",
                    "no-signature=ESP_ERR_OTA_VALIDATE_FAILED boot-slot=ota_0",
                    f"selected=ota_1 bytes={desc['ready']['size']}",
                    "boot=ready slot=ota_1 state=pending", "confirmed=ota_1 state=valid",
                    f"selected=ota_0 bytes={desc['reject']['size']}",
                    "boot=reject slot=ota_0 state=pending", "self-test=failed rollback=requested",
                    "boot=ready slot=ota_1 state=valid", "settled=ota_1 state=valid rejected=ota_0 state=invalid"]
        if actual != expected:
            raise RuntimeError(f"native state sequence differs: {actual}")
        print("\n".join(actual))
        verify_store(args.build, flash.read_bytes())
        # A new process uses the same persistent flash, checking the actual boot
        # decision after removing the emulated CPU and its RAM.
        cold_log = Path(tmp) / "cold.log"
        wait_for_run(args.qemu, flash, cold_log)
        if markers(cold_log) != expected[-2:]:
            raise RuntimeError("cold boot did not retain the stable slot")
        if args.records:
            args.records.mkdir(exist_ok=True, parents=True)
            shutil.copyfile(log, args.records / "update-uart0.log")
            shutil.copyfile(cold_log, args.records / "cold-uart0.log")
        print("PASS cold boot retained confirmed ota_1; rejected ota_0 stayed invalid")


if __name__ == "__main__":
    main()
