#!/usr/bin/env python3
"""Boot archived ESP32-S3 flash images and exercise UART1 in Espressif QEMU."""
import argparse
import hashlib
import json
from pathlib import Path
import signal
import socket
import subprocess
import tempfile
import time


def flash_image(evidence):
    args = json.loads((evidence / "flasher_args.json").read_text())
    if args["flash_settings"]["flash_size"] != "2MB":
        raise ValueError("probe expects the reference 2 MB flash layout")
    image = bytearray(b"\xff") * (2 * 1024 * 1024)
    end = 0
    for off, name in sorted(args["flash_files"].items(), key=lambda pair: int(pair[0], 0)):
        start = int(off, 0)
        data = (evidence / name).read_bytes()
        if start < end or start + len(data) > len(image):
            raise ValueError(f"invalid flash layout at {off}")
        image[start:start + len(data)] = data
        end = start + len(data)
    return image


def finish_model(process):
    status = process.poll()
    if status is not None:
        raise RuntimeError(f"ESP32-S3 model exited before the probe finished: {status}")
    process.terminate()
    status = process.wait(timeout=5)
    if status not in (0, -signal.SIGTERM):
        raise RuntimeError(f"ESP32-S3 model failed during shutdown: {status}")


def probe(qemu, evidence, vector_file=None, rom=None):
    good = bytes.fromhex("7e 03 61 62 63 82 ca 7e")
    bad = bytes.fromhex("7e 03 61 62 63 82 cb 7e")
    vectors = [{"id": "bad-abc-crc", "wire": bad.hex(), "payload": None},
               {"id": "abc", "wire": good.hex(), "payload": "616263"}]
    if vector_file:
        raw = vector_file.read_bytes()
        suite = json.loads(raw)
        print(f"vectors {vector_file.name} sha256={hashlib.sha256(raw).hexdigest()}", flush=True)
        if suite["schema"] != 1 or not suite["vectors"]:
            raise ValueError("expected nonempty protocol vector set v1")
        vectors = suite["vectors"]
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        flash, console, uart = (folder / name for name in ("flash.bin", "uart0.log", "uart1.sock"))
        flash.write_bytes(flash_image(evidence))
        args = [qemu, "-machine", "esp32s3", "-display", "none", "-monitor", "none",
                "-drive", f"file={flash},if=mtd,format=raw",
                "-serial", f"file:{console}",
                "-chardev", f"socket,id=link,path={uart},server=on,wait=off",
                "-serial", "chardev:link"]
        if rom is not None:
            args.extend(["-L", str(rom.parent)])
        observations = []
        with subprocess.Popen(args) as process:
            try:
                deadline = time.monotonic() + 30
                while not console.exists() or b"Calling app_main()" not in console.read_bytes():
                    if process.poll() is not None or time.monotonic() >= deadline:
                        log = console.read_text(errors="replace") if console.exists() else ""
                        raise RuntimeError(f"ESP32-S3 boot failed\n{log}")
                    time.sleep(0.1)
                with socket.socket(socket.AF_UNIX) as stream:
                    stream.settimeout(3)
                    stream.connect(str(uart))
                    for vector in vectors:
                        wire = bytes.fromhex(vector["wire"])
                        stream.sendall(wire)
                        if vector["payload"] is None:
                            stream.settimeout(0.4)
                            try:
                                unexpected = stream.recv(16)
                            except TimeoutError:
                                observations.append({"case": vector["id"], "echo": "", "quiet_ms": 400})
                                print(f"{vector['id']} PASS no echo (400 ms)")
                            else:
                                raise RuntimeError(f"{vector['id']}: unexpected data or EOF {unexpected!r}")
                        else:
                            stream.settimeout(3)
                            got = bytearray()
                            while len(got) < len(wire):
                                part = stream.recv(len(wire) - len(got))
                                if not part:
                                    raise RuntimeError("UART socket closed")
                                got.extend(part)
                            if got != wire:
                                raise RuntimeError(f"{vector['id']}: unexpected echo {got.hex()}")
                            observations.append({"case": vector["id"], "echo": got.hex()})
                            print(f"{vector['id']} PASS echo {got.hex(' ')}")
                    stream.settimeout(0.4)
                    try:
                        extra = stream.recv(1)
                    except TimeoutError:
                        pass
                    else:
                        raise RuntimeError(f"unexpected trailing data or EOF {extra!r}")
                finish_model(process)
                print("esp32s3 QEMU reached app_main; UART1 replay passed")
            finally:
                if process.poll() is None:
                    process.kill()
                    process.wait()
    return observations


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--qemu", default="qemu-system-xtensa")
    parser.add_argument("--evidence", type=Path,
                        default=Path(__file__).resolve().parents[3] / "engineering/records/esp32s3")
    parser.add_argument("--vectors", type=Path, help="replay an external protocol vector set v1")
    parser.add_argument("--rom", type=Path, help="select the boot ROM bound by the native tool lock")
    parser.add_argument("--observations", type=Path, help="write the completed UART observations")
    options = parser.parse_args()
    results = probe(options.qemu, options.evidence, options.vectors, options.rom)
    if options.observations:
        options.observations.write_text(json.dumps(results) + "\n")
