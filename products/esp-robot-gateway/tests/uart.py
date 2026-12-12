"""Bridge live Linux UDP peers to a gateway UART in the ESP QEMU model."""
import argparse
from hashlib import sha256
import importlib.util
import json
from pathlib import Path
import socket
import struct
import subprocess


def check(condition, problem):
    if not condition:
        raise RuntimeError(problem)


def receive(uart, size):
    data = bytearray()
    while len(data) < size:
        chunk = uart.recv(size - len(data))
        check(chunk, "UART closed")
        data.extend(chunk)
    return bytes(data)


def relay(peer, uart, vectors, observations):
    with socket.socket(socket.AF_UNIX) as serial, socket.socket(type=socket.SOCK_DGRAM) as udp:
        serial.connect(str(uart))
        udp.bind(("127.0.0.1", 0))
        udp.settimeout(3)
        for case in vectors:
            wire = bytes.fromhex(case["wire"])
            if case["payload"] is None:
                serial.sendall(wire)
                serial.settimeout(.4)
                try:
                    unexpected = serial.recv(1)
                except TimeoutError:
                    observations.append({"case": case["id"], "quiet_ms": 400})
                else:
                    raise RuntimeError(f"{case['id']} unexpectedly replied or closed: {unexpected!r}")
                continue
            magic, node, flags, boot, seq, value = struct.unpack(">2sBBHIH", bytes.fromhex(case["payload"]))
            check(magic == b"G\x01", "invalid test fixture")
            arguments = map(str, (udp.getsockname()[1], node, boot, seq, value, flags))
            with subprocess.Popen([peer, *arguments]) as live:
                datagram, address = udp.recvfrom(128)
                check(datagram == wire, f"{case['id']} peer wire differs")
                serial.settimeout(3)
                serial.sendall(datagram)
                response = receive(serial, len(wire))
                check(response == datagram, f"{case['id']} UART response differs")
                udp.sendto(response, address)
                check(live.wait(timeout=3) == 0, f"{case['id']} peer failed to acknowledge reply")
            observations.append({"case": case["id"], "node": node, "boot": boot, "sequence": seq,
                                 "flags": flags, "uart_to_peer": response.hex()})
        serial.settimeout(.4)
        try:
            extra = serial.recv(1)
        except TimeoutError:
            return
        raise RuntimeError(f"trailing UART bytes or EOF: {extra!r}")


def check_generation(folder, source_hash):
    """Check file consistency of a trusted local XPlat build before use."""
    manifest = json.loads((folder / "manifest.json").read_bytes())
    check(manifest["format"] == "xplat-build-image-v2", "unexpected image format")
    for name, expected in manifest["files"].items():
        file = folder / name
        check(file.name == name and not file.is_symlink() and sha256(file.read_bytes()).hexdigest() == expected,
              f"invalid image member {name}")
    ir = json.loads((folder / "build-ir.json").read_bytes())
    check(ir["inputs"]["project/gateway/gateway.c"] == source_hash, "different gateway source")
    return manifest["files"]["app.elf"]


def main():
    here = Path(__file__).resolve().parent
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--evidence", type=Path, required=True, help="trusted ESP gateway current directory")
    parser.add_argument("--peer", type=Path, required=True, help="trusted Linux peer current directory")
    parser.add_argument("--machine", choices=("esp32", "esp32s3", "esp32c3"), default="esp32s3")
    parser.add_argument("--qemu", required=True)
    parser.add_argument("--rom", required=True, type=Path)
    parser.add_argument("--probe", type=Path, default=here.parents[2] / "platform/providers/native/esp-idf/tests/qemu_probe.py")
    args = parser.parse_args()
    spec = importlib.util.spec_from_file_location("qemu_probe", args.probe)
    model = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(model)
    peer, esp = args.peer.resolve(strict=True), args.evidence.resolve(strict=True)
    shared = sha256((here.parent / "gateway/gateway.c").read_bytes()).hexdigest()
    identities = {"shared_source": shared, "peer": check_generation(peer, shared),
                  "gateway": check_generation(esp, shared)}
    result = model.probe(args.qemu, esp, here / "telemetry.json", args.rom, args.machine, "Gateway ready",
                         exchange=lambda *args: relay(peer / "app.elf", *args))
    print(json.dumps({"scope": "Linux UDP and model UART", "machine": args.machine,
                      "sha256": identities, "observations": result}, sort_keys=True))


if __name__ == "__main__":
    main()
