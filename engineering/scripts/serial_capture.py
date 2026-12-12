#!/usr/bin/env python3
"""Capture the five reference frames on one identified Linux UART or synthetic PTY."""
import argparse
import contextlib
import datetime
import fcntl
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import select
import stat
import sys
import tempfile
import termios
import time

if __package__:
    from .serial_identity import detect_usb, verify_usb
else:
    from serial_identity import detect_usb, verify_usb

ROOT = Path(__file__).resolve().parents[2]
VECTORS = ROOT / "tests/vectors/link-v1.json"
BAUD = {"avr": 9600, "g474-bare": 115200, "g474-freertos": 115200, "esp32s3": 115200,
        "linux-pty": 115200}
MAX_WINDOW_BYTES = 4096
LINK_V1_SHA256 = "884654434060591c28248e819857b27318f1ee251bbcfc064db74be316624aec"


def now_utc():
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


def read_regular(path, limit):
    # O_NONBLOCK and fstat reject FIFOs/devices without waiting for a producer.
    fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as source:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_size > limit:
            raise ValueError(f"expected regular file of at most {limit} bytes: {path}")
        data = source.read(limit + 1)
        if len(data) > limit:
            raise ValueError(f"file exceeds {limit} bytes: {path}")
        return data


def fixture_info(path, synthetic, report):
    raw = read_regular(path, 64 * 1024)
    report["fixture_sha256"] = hashlib.sha256(raw).hexdigest()
    def strict_object(pairs):
        result = dict(pairs)
        if len(result) != len(pairs):
            raise ValueError("duplicate JSON field in fixture")
        return result

    fixture = json.loads(raw, object_pairs_hook=strict_object)
    required = {"schema", "target", "serial", "revision", "probe", "fixture", "device", "usb", "firmware"}
    if not isinstance(fixture, dict) or set(fixture) != required:
        raise ValueError("invalid fixture fields")
    if type(fixture["schema"]) is not int or fixture["schema"] != 1:
        raise ValueError("expected fixture schema 1")
    for name in ("target", "serial", "revision", "probe", "fixture", "device"):
        value = fixture[name]
        if not isinstance(value, str) or not value.strip() or len(value) > 300:
            raise ValueError(f"missing or invalid fixture {name}")
    if not Path(fixture["device"]).is_absolute():
        raise ValueError("device path must be absolute")
    target = fixture["target"]
    if target not in BAUD or synthetic != (target == "linux-pty"):
        raise ValueError("mode and target mismatch")
    if (synthetic and fixture["usb"] is not None) or (not synthetic and not isinstance(fixture["usb"], dict)):
        raise ValueError("physical capture requires expected USB identity; PTY requires null")
    report["declarations"] = {k: fixture[k] for k in sorted(required - {"schema", "firmware"})}
    firmware = fixture["firmware"]
    if (not isinstance(firmware, dict) or set(firmware) != {"file", "sha256"} or
            not isinstance(firmware["file"], str) or not firmware["file"] or
            not isinstance(firmware["sha256"], str) or not re.fullmatch("[a-f0-9]{64}", firmware["sha256"])):
        raise ValueError("invalid firmware file or SHA-256")
    artifact = (path.parent / firmware["file"]).resolve()
    data = read_regular(artifact, 64 * 1024 * 1024)
    if not data:
        raise ValueError("empty firmware artifact")
    digest = hashlib.sha256(data).hexdigest()
    report["firmware"] = {"file": str(artifact), "sha256": digest,
                          "expected_sha256": firmware["sha256"], "bytes": len(data)}
    if digest != firmware["sha256"]:
        raise ValueError("firmware artifact digest mismatch")
    return fixture


@contextlib.contextmanager
def open_port(fixture, synthetic, report):
    device = fixture["device"]
    if not stat.S_ISCHR(os.stat(device).st_mode):
        raise ValueError("serial path is not a character device")
    fd = os.open(device, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
    try:
        device_stat = os.fstat(fd)
        if not stat.S_ISCHR(device_stat.st_mode) or not os.isatty(fd):
            raise ValueError("opened device is not a TTY")
        name = Path(os.ttyname(fd)).resolve()
        is_pty = name.parent == Path("/dev/pts") and name.name.isdecimal()
        report["port"] = {"opened_tty": str(name), "major": os.major(device_stat.st_rdev),
                          "minor": os.minor(device_stat.st_rdev)}
        if synthetic:
            if not is_pty:
                raise ValueError("synthetic mode requires a Linux PTY slave")
        else:
            if is_pty:
                raise ValueError("physical mode rejects a PTY")
            report["port"]["usb"] = detect_usb(fd)
            verify_usb(report["port"]["usb"], fixture["usb"])
        # Resolve and verify the open handle before changing settings or transmitting.
        original = termios.tcgetattr(fd)
        fcntl.ioctl(fd, termios.TIOCEXCL)
        try:
            baud = BAUD[fixture["target"]]
            speed = getattr(termios, f"B{baud}")
            settings = termios.tcgetattr(fd)
            settings[:6] = [0, 0, termios.CS8 | termios.CREAD | termios.CLOCAL, 0, speed, speed]
            settings[6][termios.VMIN] = 1
            settings[6][termios.VTIME] = 0
            termios.tcsetattr(fd, termios.TCSANOW, settings)
            report["port"].update(baud=baud, framing="8N1", flow_control="none")
            yield fd
        finally:
            # Do not drain queued TX here; a detached or stopped port must not hang.
            try:
                termios.tcsetattr(fd, termios.TCSANOW, original)
            except (OSError, termios.error) as error:
                report["restore_error"] = str(error)
            try:
                fcntl.ioctl(fd, termios.TIOCNXCL)
            except OSError as error:
                report["exclusive_release_error"] = str(error)
    finally:
        os.close(fd)


def capture_rx(fd, deadline, row, start):
    """Observe the entire fixed window, including trailing bytes and silence."""
    while (remaining := deadline - time.monotonic()) > 0:
        if not select.select([fd], [], [], remaining)[0]:
            break
        available = MAX_WINDOW_BYTES - len(row["rx_hex"]) // 2
        if available <= 0:
            raise ValueError("RX capture limit reached; observation stopped")
        try:
            data = os.read(fd, min(available, 512))
        except BlockingIOError:
            continue
        if not data:
            raise OSError("serial disconnect or EOF")
        row["rx_hex"] += data.hex()
        row["events"].append({"us": (time.monotonic_ns() - start) // 1000,
                              "rx_hex": data.hex()})


def transmit(fd, deadline, wire, row, start):
    offset = 0
    while offset < len(wire):
        remaining = deadline - time.monotonic()
        if remaining <= 0 or not select.select([], [fd], [], remaining)[1]:
            raise TimeoutError("serial write deadline")
        try:
            size = os.write(fd, wire[offset:])
        except BlockingIOError:
            continue
        if not size:
            raise OSError("serial write returned zero")
        submitted = wire[offset:offset + size].hex()
        row["tx_hex"] += submitted
        row["events"].append({"us": (time.monotonic_ns() - start) // 1000, "tx_hex": submitted})
        offset += size


def capture(args):
    source = "synthetic-pty" if args.synthetic_pty else "physical-port-attempt"
    start = time.monotonic_ns()
    report = {"schema": 1, "source": source, "hil_qualified": False, "status": "failed",
              "started_utc": now_utc(), "system": platform.platform(),
              "collector_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
              "identity_helper_sha256": hashlib.sha256(Path(__file__).with_name("serial_identity.py").read_bytes()).hexdigest(),
              "window_ms": args.window_ms, "settle_ms": args.settle_ms,
              "startup": {"rx_hex": "", "events": []}, "cases": []}
    active = None
    try:
        raw = read_regular(VECTORS, 64 * 1024)
        report["vectors_sha256"] = hashlib.sha256(raw).hexdigest()
        if report["vectors_sha256"] != LINK_V1_SHA256:
            raise ValueError("frozen link-v1 corpus digest mismatch")
        suite = json.loads(raw)
        if suite["schema"] != 1 or len(suite["vectors"]) != 5:
            raise ValueError("expected the five protocol vectors")
        for vector in suite["vectors"]:
            wire = bytes.fromhex(vector["wire"]).hex()
            report["cases"].append({"id": vector["id"], "request_hex": wire,
                                    "expected_rx_hex": wire if vector["payload"] is not None else "",
                                    "tx_hex": "", "rx_hex": "", "events": [], "status": "not-run"})
        fixture = fixture_info(args.fixture, args.synthetic_pty, report)
        with open_port(fixture, args.synthetic_pty, report) as fd:
            capture_rx(fd, time.monotonic() + args.settle_ms / 1000, report["startup"], start)
            for active in report["cases"]:
                active["started_us"] = (time.monotonic_ns() - start) // 1000
                transmit(fd, time.monotonic() + args.window_ms / 1000,
                         bytes.fromhex(active["request_hex"]), active, start)
                capture_rx(fd, time.monotonic() + args.window_ms / 1000, active, start)
                active["finished_us"] = (time.monotonic_ns() - start) // 1000
                active["status"] = "passed" if active["rx_hex"] == active["expected_rx_hex"] else "failed"
                if active["status"] == "failed":
                    active["error"] = "observed window differs from expected octets"
            active = None
        mismatched = [row["id"] for row in report["cases"] if row["status"] != "passed"]
        if mismatched:
            report["error"] = "failed observation windows: " + ", ".join(mismatched)
        elif "restore_error" in report or "exclusive_release_error" in report:
            report["error"] = "capture completed with serial cleanup error"
        else:
            report["status"] = "passed"
    except (OSError, ValueError, KeyError, TypeError, termios.error, KeyboardInterrupt) as error:
        report["error"] = str(error) or type(error).__name__
        if active is not None:
            active.update(status="failed", error=report["error"],
                          finished_us=(time.monotonic_ns() - start) // 1000)
    report["finished_utc"] = now_utc()
    report["elapsed_us"] = (time.monotonic_ns() - start) // 1000
    return report


def publish(args):
    # Reserve the name before talking to a peer. The final hard link is atomic
    # and never overwrites another capture, including one made outside this tool.
    output = args.output.absolute()
    output.parent.mkdir(parents=True, exist_ok=True)
    lock = output.with_name(output.name + ".lock")
    reserved = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    try:
        if os.path.lexists(output):
            raise FileExistsError(f"capture already exists: {output}")
        report = capture(args)
        with tempfile.NamedTemporaryFile(dir=output.parent, delete=False) as pending:
            stage = Path(pending.name)
            try:
                pending.write((json.dumps(report, indent=2) + "\n").encode())
                pending.flush()
                os.fsync(pending.fileno())
                os.link(stage, output)
                directory = os.open(output.parent, os.O_RDONLY | os.O_DIRECTORY)
                try:
                    os.fsync(directory)
                finally:
                    os.close(directory)
            finally:
                stage.unlink(missing_ok=True)
        print(f"{report['status']} {report['source']} {output}")
        return 0 if report["status"] == "passed" else 1
    finally:
        os.close(reserved)
        lock.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixture", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--synthetic-pty", action="store_true",
                        help="require a PTY and mark the entire capture as synthetic")
    parser.add_argument("--window-ms", type=int, default=300)
    parser.add_argument("--settle-ms", type=int, default=500)
    args = parser.parse_args()
    if not 10 <= args.window_ms <= 3000 or not 0 <= args.settle_ms <= 5000:
        parser.error("window must be 10..3000 ms and settle 0..5000 ms")
    try:
        return publish(args)
    except OSError as error:
        print(str(error), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
