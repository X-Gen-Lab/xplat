#!/usr/bin/env python3
"""Boot archived ESP32-S3 flash images and exercise UART1 in Espressif QEMU."""
import argparse
import json
from pathlib import Path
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


def probe(qemu, evidence):
    good = bytes.fromhex("7e 03 61 62 63 82 ca 7e")
    bad = bytes.fromhex("7e 03 61 62 63 82 cb 7e")
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        flash, console, uart = (folder / name for name in ("flash.bin", "uart0.log", "uart1.sock"))
        flash.write_bytes(flash_image(evidence))
        args = [qemu, "-machine", "esp32s3", "-display", "none", "-monitor", "none",
                "-drive", f"file={flash},if=mtd,format=raw",
                "-serial", f"file:{console}",
                "-chardev", f"socket,id=link,path={uart},server=on,wait=off",
                "-serial", "chardev:link"]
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
                    stream.sendall(bad)
                    stream.settimeout(0.4)
                    try:
                        unexpected = stream.recv(16)
                    except TimeoutError:
                        pass
                    else:
                        raise RuntimeError(f"bad CRC generated output {unexpected.hex()}")
                    stream.sendall(good)
                    stream.settimeout(3)
                    got = bytearray()
                    while len(got) < len(good):
                        part = stream.recv(len(good) - len(got))
                        if not part:
                            raise RuntimeError("UART socket closed")
                        got.extend(part)
                    if got != good:
                        raise RuntimeError(f"unexpected echo: {got.hex()}")
                print("esp32s3 QEMU reached app_main; bad CRC produced no echo; valid frame:", got.hex(" "))
            finally:
                process.terminate()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--qemu", default="qemu-system-xtensa")
    parser.add_argument("--evidence", type=Path,
                        default=Path(__file__).resolve().parents[2] / "evidence/esp32s3")
    options = parser.parse_args()
    probe(options.qemu, options.evidence)
