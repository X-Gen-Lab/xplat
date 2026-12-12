"""Run gateway, AVR, G474 and Linux product images concurrently over live ports."""
import argparse
from binascii import crc_hqx
from hashlib import sha256
import json
from pathlib import Path
import re
import socket
import struct
import subprocess
import sys
import tempfile
import time
from zipfile import ZipFile

from model_nodes import build_avr_bridge, controller, observer, remote
from model_support import check, check_generation, load_probe
from uart import receive

HERE = Path(__file__).resolve().parent
ROLES = {"remote-app": "avr", "controller-app": "g474-freertos",
         "gateway-app": "esp32s3-idf55", "linux-observer": "host"}


def unpack(root, archive, expected, work):
    # Execute only the caller-pinned ZIP. Do not resolve mutable output aliases.
    frozen = work / "product.zip"
    frozen.write_bytes(archive.read_bytes())
    check(sha256(frozen.read_bytes()).hexdigest() == expected, "wrong product SHA-256")
    product = root / "products/esp-robot-gateway"
    subprocess.run([sys.executable, root / "xplat.py", "verify", "--product", product / "product.json",
                    "--archive", frozen, "--sha256", expected], check=True, timeout=90)
    shared = sha256((product / "gateway/gateway.c").read_bytes()).hexdigest()
    node = sha256((product / "node/main.c").read_bytes()).hexdigest()
    identities = {}
    with ZipFile(frozen) as bundle:
        images = json.loads(bundle.read("inventory.json"))["images"]
        check(len(images) == 6, "expected full six-member product")
        for role, target in ROLES.items():
            folder = work / role
            folder.mkdir()
            for member in images[role]:
                check(Path(member).name == member and member not in {"", ".", ".."}, "unexpected member name")
                (folder / member).write_bytes(bundle.read(f"images/{role}/{member}"))
            identities[role] = check_generation(folder, shared)
            plan = json.loads((folder / "build-ir.json").read_bytes())
            check(plan["target"] == target, "wrong product role")
            if target in ("avr", "g474-freertos"):
                check(plan["inputs"]["project/node/main.c"] == node, "different node firmware")
    (work / "linux-observer/app.elf").chmod(0o700)
    return {"gateway_source": shared, "node_source": node, "elf": identities}


def frame(payload):
    body = bytes([len(payload)]) + payload
    raw = body + crc_hqx(body, 0xffff).to_bytes(2, "big")
    return b"~" + raw.replace(b"}", b"}]").replace(b"~", b"}^") + b"~"


def quiet(serial, message):
    serial.settimeout(.4)
    serial.sendall(message)
    try:
        unexpected = serial.recv(1)
    except TimeoutError:
        return
    raise RuntimeError(f"unexpected S3 response or closed port {unexpected!r}")


def expirations(console, mask):
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        masks = [int(n) for n in re.findall(r"Gateway timeout mask=(\d+)\r?\n", console.read_text(errors="replace"))]
        observed = 0
        for bits in masks:
            observed |= bits
        if observed & mask == mask:
            return masks
        time.sleep(.1)
    raise TimeoutError(f"missing gateway heartbeat expiry {mask}, observed {masks}")


def exercise(root, work, images, qemu, rom):
    model = load_probe(root / "platform/providers/native/esp-idf/tests/qemu_probe.py")
    simulator = build_avr_bridge(root, work)
    gateway = images["gateway-app"]
    rounds = []
    with (controller(root, work, images["controller-app"] / "app.elf") as chassis,
          observer(work, images["linux-observer"] / "app.elf") as (forward, status)):
        check(chassis(frame(b"abc")) == frame(b"abc"), "G474 UART diagnostic failed")

        def relay(uart, vectors, events):
            console = uart.with_name("uart0.log")
            with socket.socket(socket.AF_UNIX) as serial:
                serial.connect(str(uart))

                def report(exchange, node, boot, sequence, value, flags=0):
                    # The fixture supplies a reading. Both MCU firmwares independently
                    # own sequence allocation and encode the accepted telemetry.
                    request = frame(struct.pack(">2sBBHH", b"S\x01", node, flags, boot, value))
                    wire = exchange(request)
                    expected = frame(struct.pack(">2sBBHIH", b"G\x01", node, flags, boot, sequence, value))
                    check(wire == expected, f"node {node} returned {wire.hex()}, expected {expected.hex()}")
                    serial.settimeout(5)
                    serial.sendall(wire)
                    ack = receive(serial, len(wire))
                    check(ack == wire, "gateway ACK differs")
                    check(exchange(ack) == frame(b"A\x01"), f"node {node} did not accept the gateway ACK")
                    check(not exchange(ack), "duplicate ACK was accepted")
                    sample = dict(node=node, boot=boot, sequence=sequence, value=value, flags=flags)
                    observed = forward(ack, sample)
                    events.append({"sample": sample, "request": request.hex(), "wire": wire.hex(),
                                   "ack": ack.hex(), "observer": observed})
                    return wire

                if not rounds:
                    with remote(simulator, images["remote-app"] / "app.elf") as power:
                        bad = bytearray(frame(b"S\x01\x01\x00\xff\xff\x00\x01"))
                        bad[5] ^= 1
                        check(not power(bad), "AVR accepted an invalid CRC")
                        original = report(power, 1, 65535, 1, 0x7d7e)
                        check(not power(frame(b"S\x01\x01\x00\x00\x00\x00\x02")),
                              "AVR accepted a boot change without restart")
                        quiet(serial, original)
                        report(chassis, 2, 7, 1, 513, 3)
                        fault = status()
                        check(fault["accepted"] == 2 and fault["faults"] == 2 and fault["update_failures"] == 1,
                              "fault or update failure not propagated")
                        check("Gateway node=2 accepted=2 update_errors=1" in console.read_text(errors="replace"),
                              "missing S3 update failure observation")
                    # AVR really exits. The other three processes remain active.
                    events.append({"timeout_masks": expirations(console, 3)})
                    with remote(simulator, images["remote-app"] / "app.elf") as power:
                        report(power, 1, 0, 1, 125)
                        quiet(serial, original)
                        report(chassis, 2, 7, 2, 514)
                    recovered = status()
                    check(recovered["accepted"] == 4 and recovered["restarts"] == 1 and not recovered["faults"],
                          "node recovery differs")
                    events.append({"rejected": ["bad AVR CRC", "boot change in session", "duplicate", "older boot"]})
                else:
                    report(chassis, 2, 7, 3, 515)
                    check("Gateway node=2 accepted=1 update_errors=0" in console.read_text(errors="replace"),
                          "gateway did not restart cleanly")
                    continued = status()
                    check(continued["accepted"] == 5 and continued["update_failures"] == 1,
                          "Linux or G474 state did not survive the S3 restart")

        for _ in range(2):
            rounds.append(model.probe(qemu, gateway, HERE / "telemetry.json", rom, "esp32s3", "Gateway ready",
                                      exchange=relay))
    return rounds


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=HERE.parents[2], help="trusted XPlat checkout")
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--sha256", required=True, help="trusted product digest")
    parser.add_argument("--qemu", default="qemu-system-xtensa")
    parser.add_argument("--rom", type=Path, required=True)
    args = parser.parse_args()
    root = args.root.resolve(strict=True)
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        identities = unpack(root, args.archive, args.sha256, work)
        observations = exercise(root, work, {key: work / key for key in ROLES}, args.qemu, args.rom.resolve(strict=True))
        print(json.dumps({"scope": "live simavr, Renode, S3 QEMU and Linux, host-routed UART and sockets",
                          "product_sha256": args.sha256, "identities": identities, "boots": observations}, sort_keys=True))


if __name__ == "__main__":
    main()
