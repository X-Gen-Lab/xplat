"""Run the gateway's actual staged update and rollback on persistent S3 model flash."""
import argparse
from binascii import crc32
from hashlib import sha256
import json
from pathlib import Path
import struct
import subprocess
import tempfile
import time

from model_support import check, check_generation, load_probe
from nvs import config, generate


def states(data):
    result = {}
    for position in (0, 4096):
        record = data[position:position + 32]
        if record == b"\xff" * 32:
            continue
        count, state, checksum = struct.unpack("<I20xII", record)
        check(count not in (0, 0xffffffff) and checksum == crc32(record[:4], 0xffffffff), "otadata CRC or sequence")
        slot = f"ota_{(count - 1) % 2}"
        check(slot not in result, "conflicting slot selection")
        result[slot] = state
    return result


def boot(model, args, flash, expected, *, reject=False):
    console = flash.with_suffix(".log")
    console.write_text("")
    command = [args.qemu, "-machine", "esp32s3", "-display", "none", "-monitor", "none",
               "-drive", f"file={flash},if=mtd,format=raw", "-serial", f"file:{console}",
               "-L", str(args.rom.resolve(strict=True).parent)]
    settle = "Gateway stopped" if reject else "Gateway heap="
    with subprocess.Popen(command) as process:
        try:
            deadline = time.monotonic() + 90
            while True:
                text = console.read_text(errors="replace").partition("Calling app_main()")[2]
                lines = [line.rstrip("\r") for line in text.split("\n")[:-1]]
                if any(line.startswith(settle) for line in lines):
                    actual = [line for line in lines if line.startswith("OTA ")]
                    check(actual == expected, f"unexpected OTA transaction {actual}, expected {expected}")
                    model.finish_model(process)
                    return [line for line in lines if line.startswith(("OTA ", "Gateway "))]
                check(process.poll() is None and time.monotonic() < deadline, f"boot incomplete {text[-1200:]}")
                time.sleep(.1)
        finally:
            if process.poll() is None:
                process.kill()
                process.wait()


def run(args, folder):
    here = Path(__file__).resolve().parent
    evidence = args.evidence.resolve(strict=True)
    model = load_probe(args.probe)
    elf = check_generation(evidence, sha256((here.parent / "gateway/gateway.c").read_bytes()).hexdigest())
    ir = json.loads((evidence / "build-ir.json").read_bytes())
    for filename in ("idf/main.c", "idf/update.c", "partitions.csv"):
        check(ir["inputs"]["project/" + filename] == sha256((here.parent / filename).read_bytes()).hexdigest(),
              "different gateway update inputs")
    plan = json.loads((evidence / "flash-plan.json").read_bytes())
    check(plan["chip"] == "esp32s3", "expected S3")
    parts = {entry["name"]: slice(entry["offset"], entry["offset"] + entry["bytes"])
             for entry in plan["partitions"]}
    settings, staged, ota = (parts[key] for key in ("nvs", "candidate", "otadata"))
    image = (evidence / "app.bin").read_bytes()
    size = len(image)
    check(size <= staged.stop - staged.start, "image too large for candidate partition")
    factory = model.flash_image(evidence)
    check(factory[staged] == b"\xff" * (staged.stop - staged.start), "preloaded candidate")
    flash = folder / "flash.bin"
    observations = []

    def provision(data, release=None, corrupt=False):
        record = bytearray(config(3000))
        if corrupt:
            record[-1] ^= 1
        rows = f"config,data,hex2bin,{record.hex()}\n"
        if release is not None:
            rows += f"release,data,hex2bin,{release.hex()}\n"
        data[settings] = generate(args.generator.resolve(strict=True), folder, settings.stop - settings.start, rows)

    def cycle(name, data, expected, *, reject=False):
        flash.write_bytes(data)
        lines = boot(model, args, flash, expected, reject=reject)
        result = bytearray(flash.read_bytes())
        check(len(result) == len(factory), "flash geometry changed")
        observations.append({"case": name, "console": lines, "otadata": states(result[ota]),
                             "flash_sha256": sha256(result).hexdigest()})
        return result

    def request(blob):
        return b"U\x01" + len(blob).to_bytes(4, "big") + sha256(blob).digest()

    running = "OTA running=ota_0 trial=0 healthy=1"
    confirmed = "OTA running=ota_1 trial=0 healthy=1"
    selected = f"OTA verified next=ota_1 bytes={size}"
    release = request(image)
    # The native bootloader initializes erased otadata on first OTA-slot boot.
    factory = cycle("baseline-boot", factory, [running])
    for case, blob, approval, error in (
            ("no-approval", image, None, None),
            ("wrong-length", image, release[:-1], 260),
            ("wrong-digest", image, release[:6] + bytes(32), 0x1503),
            ("truncated", image[:-32], request(image[:-32]), 0x1503)):
        medium = factory.copy()
        medium[staged.start:staged.start + len(blob)] = blob
        provision(medium, approval)
        lines = [running] + ([f"OTA rejected error={error}"] if error else [])
        after = cycle(case, medium, lines)
        check(after[ota] == factory[ota] and after[parts["ota_0"]] == factory[parts["ota_0"]],
              "failed request changed active selection or firmware")
        if case != "truncated":
            check(after[parts["ota_1"]] == factory[parts["ota_1"]], "early refusal erased or changed an image")
    medium = factory.copy()
    medium[staged.start:staged.start + size] = image
    provision(medium, release)
    medium = cycle("prepare-transfer-verify-activate", medium, [running, selected])
    check(medium[parts["ota_1"]][:size] == image, "inactive image differs from candidate")
    check(states(medium[ota]).get("ota_1") == 0, "new slot was not selected")
    medium = cycle("trial-confirm", medium, ["OTA running=ota_1 trial=1 healthy=1", "OTA confirmed=ota_1"])
    check(states(medium[ota]).get("ota_1") == 2, "confirmation did not persist")
    medium = cycle("cold-boot-no-replay", medium, [confirmed])
    provision(medium, release)
    medium = cycle("second-update", medium, [confirmed, f"OTA verified next=ota_0 bytes={size}"])
    check(states(medium[ota]) == {"ota_0": 0, "ota_1": 2}, "expected new and valid slots")
    # Inject a bad application record after selection, before trial startup.
    # It affects both slots. The old, confirmed app stays stopped until repair.
    provision(medium, corrupt=True)
    medium = cycle("trial-rejected", medium, ["OTA running=ota_0 trial=1 healthy=0",
                                               "OTA running=ota_1 trial=0 healthy=0"], reject=True)
    check(states(medium[ota]) == {"ota_0": 3, "ota_1": 2}, "rollback did not persist")
    provision(medium)
    medium = cycle("recovered-after-config-repair", medium, [confirmed])
    check(states(medium[ota]) == {"ota_0": 3, "ota_1": 2}, "invalid trial became current")
    print(json.dumps({"scope": "S3 model, same-image maintenance, local NVS approval, no distribution or signing",
                      "app_sha256": sha256(image).hexdigest(), "elf_sha256": elf,
                      "observations": observations}, sort_keys=True))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--evidence", type=Path, required=True)
    parser.add_argument("--qemu", default="qemu-system-xtensa")
    parser.add_argument("--rom", required=True, type=Path)
    parser.add_argument("--generator", required=True, type=Path, help="IDF nvs_partition_gen.py")
    parser.add_argument("--probe", type=Path, default=Path(__file__).resolve().parents[3] /
                        "platform/providers/native/esp-idf/tests/qemu_probe.py")
    with tempfile.TemporaryDirectory() as directory:
        run(parser.parse_args(), Path(directory))
