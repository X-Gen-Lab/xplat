"""Reboot the real S3 gateway with a file-backed flash and IDF-generated NVS."""
import argparse
from binascii import crc_hqx
from hashlib import sha256
import json
from pathlib import Path
import re
import struct
import subprocess
import sys
import tempfile
import time

from model_support import check, check_generation, load_probe


def config(timeout, version=1):
    body = struct.pack(">cBHH", b"G", version, timeout, 8883)
    return body + struct.pack(">H", crc_hqx(body, 0xffff))


def generate(tool, folder, size, data):
    csv = folder / "settings.csv"
    csv.write_text("key,type,encoding,value\nxplat-robot,namespace,,\n"
                   + (f"config,data,hex2bin,{data.hex()}\n" if isinstance(data, bytes) else data))
    subprocess.run([sys.executable, tool, "generate", csv.name, "nvs.bin", str(size)],
                   cwd=folder, timeout=30, capture_output=True, check=True)
    image = (folder / "nvs.bin").read_bytes()
    check(len(image) == size, "wrong generated NVS size")
    return image


def boot(model, args, flash, console, expected):
    console.write_text("")
    command = [args.qemu, "-machine", "esp32s3", "-display", "none", "-monitor", "none",
               "-drive", f"file={flash},if=mtd,format=raw", "-serial", f"file:{console}",
               "-L", str(args.rom.resolve(strict=True).parent)]
    with subprocess.Popen(command) as process:
        try:
            finish = time.monotonic() + 45
            while True:
                log = console.read_text(errors="replace")
                app = log.partition("Calling app_main()")[2]
                lines = [line.rstrip("\r") for line in app.split("\n")[:-1] if line.startswith("Gateway ")]
                if len(lines) >= 2:
                    check(lines[0] == expected, f"unexpected gateway startup {lines}")
                    if "ready" in expected:
                        check(re.fullmatch(r"Gateway heap=\d+ minimum=\d+ stack_free=\d+", lines[1]),
                              "missing runtime diagnostics")
                    else:
                        check(lines[1] == "Gateway stopped network=0 io=0 loop=0 nvs=0", f"failed to release {lines}")
                    model.finish_model(process)
                    return lines
                check(process.poll() is None and time.monotonic() < finish, f"startup failed {log[-500:]}")
                time.sleep(.1)
        finally:
            if process.poll() is None:
                process.kill()
                process.wait()


def run(args, folder):
    here = Path(__file__).resolve().parent
    model = load_probe(args.probe)
    image = args.evidence.resolve(strict=True)
    source_hash = sha256((here.parent / "gateway/gateway.c").read_bytes()).hexdigest()
    digest = check_generation(image, source_hash)
    plan = json.loads((image / "flash-plan.json").read_bytes())
    check(plan["chip"] == "esp32s3", "expected a gateway S3 generation")
    nvs, = [part for part in plan["partitions"] if part["name"] == "nvs"]
    size, start = nvs["bytes"], nvs["offset"]
    region = slice(start, start + size)
    factory = model.flash_image(image)
    check(factory[region] == b"\xff" * size, "NVS must start erased")
    flash, console = folder / "flash.bin", folder / "console.log"
    flash.write_bytes(factory)
    previous = None
    observations = []
    for name, record, expected in [
            ("first", None, "Gateway ready nodes=3 timeout=3000"),
            ("reboot", None, "Gateway ready nodes=3 timeout=3000"),
            ("provisioned", config(777), "Gateway ready nodes=3 timeout=777"),
            ("bad-crc", config(777)[:-1] + bytes([config(777)[-1] ^ 1]), "Gateway startup=265 trial=0"),
            ("short", config(777)[:-1], "Gateway startup=260 trial=0"),
            ("oversize", config(777) + b"a", "Gateway startup=4364 trial=0"),
            ("future-version", config(777, 2), "Gateway startup=266 trial=0"),
            ("wrong-type", "config,data,string,invalid\n", "Gateway startup=4355 trial=0"),
            ("wrong-host-type", "broker,data,hex2bin,616263\n", "Gateway startup=4355 trial=0"),
            ("malformed-host", "broker,data,string,tcp://name\n", "Gateway startup=258 trial=0"),
            ("orphan-udp", "udp,data,string,127.0.0.1\n", "Gateway startup=258 trial=0"),
            ("malformed-udp", "broker,data,string,localhost\nudp,data,string,0.0.0.300\n",
             "Gateway startup=258 trial=0"),
            ("invalid-timeout", config(99), "Gateway startup=265 trial=0")]:
        if record is not None:
            staged = factory.copy()
            previous = generate(args.generator.resolve(strict=True), folder, size, record)
            staged[region] = previous
            flash.write_bytes(staged)
        lines = boot(model, args, flash, console, expected)
        saved = flash.read_bytes()[region]
        if previous is None:
            check(saved != factory[region] and config(3000) in saved, "default configuration not persisted")
        else:
            check(saved == previous, f"{name} changed NVS silently")
        previous = saved
        observations.append({"case": name, "console": lines, "nvs_sha256": sha256(saved).hexdigest()})
    print(json.dumps({"scope": "S3 model flash only", "elf_sha256": digest,
                      "observations": observations}, sort_keys=True))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--evidence", type=Path, required=True)
    parser.add_argument("--qemu", required=True)
    parser.add_argument("--rom", required=True, type=Path)
    parser.add_argument("--generator", required=True, type=Path, help="IDF nvs_partition_gen.py")
    parser.add_argument("--probe", type=Path, default=Path(__file__).resolve().parents[3] /
                        "platform/providers/native/esp-idf/tests/qemu_probe.py")
    with tempfile.TemporaryDirectory() as directory:
        run(parser.parse_args(), Path(directory))
