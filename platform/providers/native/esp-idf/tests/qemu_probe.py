#!/usr/bin/env python3
"""Boot an ESP-IDF flash plan and observe UART0 and optional UART1 in Espressif QEMU."""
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
    size = args["flash_settings"]["flash_size"]
    if size not in {"2MB", "4MB", "8MB", "16MB"}:
        raise ValueError(f"unsupported QEMU flash capacity {size!r}")
    image = bytearray(b"\xff") * (int(size[:-2]) * 1024 * 1024)
    end = 0
    for off, name in sorted(args["flash_files"].items(), key=lambda pair: int(pair[0], 0)):
        start = int(off, 0)
        if Path(name).is_absolute() or ".." in Path(name).parts or (evidence / name).resolve() != evidence.resolve() / name:
            raise ValueError(f"unsafe flash member {name!r}")
        data = (evidence / name).read_bytes()
        if not data or start < end or start + len(data) > len(image):
            raise ValueError(f"invalid flash layout at {off}")
        image[start:start + len(data)] = data
        end = start + len(data)
    return image


def finish_model(process):
    status = process.poll()
    if status is not None:
        raise RuntimeError(f"Espressif model exited before the probe finished: {status}")
    process.terminate()
    status = process.wait(timeout=5)
    if status not in (0, -signal.SIGTERM):
        raise RuntimeError(f"Espressif model failed during shutdown: {status}")


def replay(uart, vectors, observations):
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


def application_state(log, mode):
    """Evaluate all console output since the first SDK dispatch, including model shutdown."""
    _, started, app = log.partition("Calling app_main()")
    if not started:
        return None
    failures = ("Guru Meditation Error", "abort() was called", "assert failed:", "Rebooting...",
                "ESP_ERROR_CHECK failed:", "Task watchdog got triggered", "Calling app_main()", "rst:0x")
    if any(reason in app for reason in failures):
        raise RuntimeError(f"ESP application fault or restart after dispatch: {app[-1200:]}")
    returned = "Returned from app_main()" in app
    if mode == "running" and returned:
        raise RuntimeError("resident ESP application returned")
    if mode == "returned" and not returned:
        return None
    return app


def probe(qemu, evidence, vector_file=None, rom=None, machine="esp32s3", expected=None, *, exchange=replay, completion=None, outcome=None):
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
        if not any(v["payload"] is not None and bytes.fromhex(v["wire"]) for v in vectors):
            raise ValueError("UART peer requires a nonempty positive echo")
    elif expected:
        vectors = []
    mode = completion or ("running" if vectors else "returned")
    if mode not in ("running", "returned"):
        raise ValueError("unknown ESP completion contract")
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        flash, console, uart = (folder / name for name in ("flash.bin", "uart0.log", "uart1.sock"))
        flash.write_bytes(flash_image(evidence))
        args = [qemu, "-machine", machine, "-display", "none", "-monitor", "none",
                "-drive", f"file={flash},if=mtd,format=raw",
                "-serial", f"file:{console}"]
        if vectors:
            args.extend(["-chardev", f"socket,id=link,path={uart},server=on,wait=off", "-serial", "chardev:link"])
        if rom is not None:
            args.extend(["-L", str(rom.parent)])
        observations = []
        with subprocess.Popen(args) as process:
            try:
                deadline = time.monotonic() + 30
                while True:
                    log = console.read_text(errors="replace") if console.exists() else ""
                    app = application_state(log, mode)
                    if app is not None:
                        if not expected:
                            break
                        # Match only complete application lines after the bootloader and runtime.
                        found = next((line for line in app.split("\n")[:-1] if line.startswith(expected)), None)
                        if found:
                            observations.append({"console": found})
                            break
                    if process.poll() is not None or time.monotonic() >= deadline:
                        raise RuntimeError(f"{machine} boot or output failed, expected {expected!r}\n{log[-2000:]}")
                    time.sleep(0.1)
                if vectors:
                    exchange(uart, vectors, observations)
                # Keep observing beyond the first success marker. Bound the claim
                # to this window and the complete UART trace, including teardown.
                time.sleep(0.5)
                finish_model(process)
                final = application_state(console.read_text(errors="replace"), mode)
                if final is None:
                    raise RuntimeError("incomplete ESP execution trace")
                if outcome is not None:
                    state = "returned" if "Returned from app_main()" in final else "running"
                    outcome.write_text(json.dumps(dict(state=state, post_observation_ms=500, fault_or_restart=False)))
                print(f"{machine} QEMU reached app_main, observed {len(observations)} cases")
            finally:
                if process.poll() is None:
                    process.kill()
                    process.wait()
    return observations


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--machine", default="esp32s3")
    parser.add_argument("--expect", help="require application output on UART0")
    parser.add_argument("--qemu", default="qemu-system-xtensa")
    parser.add_argument("--evidence", type=Path,
                        default=Path(__file__).resolve().parents[5] / "engineering/records/esp32s3")
    parser.add_argument("--vectors", type=Path, help="replay an external protocol vector set v1")
    parser.add_argument("--rom", type=Path, help="select the boot ROM bound by the native tool lock")
    parser.add_argument("--observations", type=Path, help="write the completed UART observations")
    parser.add_argument("--outcome", type=Path, help="write application outcome after final console checks")
    parser.add_argument("--completion", choices=("running", "returned"))
    options = parser.parse_args()
    results = probe(options.qemu, options.evidence, options.vectors, options.rom, options.machine, options.expect,
                    completion=options.completion, outcome=options.outcome)
    if options.observations:
        options.observations.write_text(json.dumps(results) + "\n")
