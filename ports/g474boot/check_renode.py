#!/usr/bin/env python3
"""Boot the unpatched reference ELF and query its UART on an erased G474 model.

The base board models a Cortex-M CPU, UART, SysTick, GPIO and watchdog.
This read-only probe supplies the missing G474 identity, RCC, option-byte and
idle-controller register values. It does not model Flash programming pulses.
"""
import argparse
import gzip
import hashlib
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile
import zlib


ROOT = Path(__file__).resolve().parents[2]
BOARD = ROOT / "ports/g474/simulation/nucleo-g474re.repl"
BOOT = ROOT / "evidence/g474boot/boot.elf.gz"
HEADER = struct.Struct("<4sBBHI")
RCC_MODEL = '''rcc: Python.PythonPeripheral @ sysbus 0x40021000
    size: 0x400
    initable: true
    filename: "scripts/pydev/flipflop.py"'''
REGISTERS = '''rcc: Memory.ArrayMemory @ sysbus 0x40021000
    size: 0x400
flashControl: Memory.ArrayMemory @ sysbus 0x40022000
    size: 0x400
syscfg: Memory.ArrayMemory @ sysbus 0x40010000
    size: 0x100
debugId: Memory.ArrayMemory @ sysbus 0xe0042000
    size: 0x100
flashSize: Memory.ArrayMemory @ sysbus 0x1fff75e0
    size: 0x4'''


def request(command, tag):
    payload = HEADER.pack(b"UFF1", command, 0, 0, tag)
    return payload + struct.pack("<I", zlib.crc32(payload))


def response(capture, command, tag):
    if len(capture) < HEADER.size + 8:
        raise ValueError(f"truncated UFF response for request {tag}: {capture.hex()}")
    magic, opcode, flags, size, observed_tag = HEADER.unpack_from(capture)
    end = HEADER.size + size
    if ((magic, opcode, flags, observed_tag) != (b"UFF1", command | 0x80, 0, tag)
            or size < 4 or len(capture) < end + 4):
        raise ValueError("truncated or mismatched UFF response")
    if zlib.crc32(capture[:end]) != struct.unpack_from("<I", capture, end)[0]:
        raise ValueError("bad response CRC-32")
    if struct.unpack_from("<i", capture, HEADER.size)[0] != 0:
        raise ValueError("UFF operation returned an error")
    return capture[HEADER.size + 4:end], capture[end + 4:]


def run(elf, renode):
    executable = shutil.which(renode)
    if not executable:
        raise ValueError("Renode executable missing")
    executable = str(Path(executable).resolve())
    firmware = elf.read_bytes()
    if elf.suffix == ".gz":
        firmware = gzip.decompress(firmware)
    template = BOARD.read_text()
    if template.count(RCC_MODEL) != 1:
        raise ValueError("unexpected base board RCC model")
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        boot = folder / "boot.elf"
        boot.write_bytes(firmware)
        (folder / "board.repl").write_text(template.replace(RCC_MODEL, REGISTERS))
        (folder / "erased.bin").write_bytes(b"\xff" * 524288)
        capture = folder / "uart.bin"
        commands = [
            "mach create", "machine LoadPlatformDescription @board.repl",
            "sysbus LoadBinary @erased.bin 0x08000000", "sysbus LoadELF @boot.elf",
            "cpu0 VectorTableOffset 0x08000000",
            # The stock NVIC for this cortex-m4f reports a Cortex-M7 CPUID.
            'sysbus SetHookAfterPeripheralRead nvic0 "if offset == 0xd00: value = 0x410fc241"',
            "sysbus WriteDoubleWord 0xe0042000 0x469", "sysbus WriteWord 0x1fff75e0 512",
            "sysbus WriteDoubleWord 0x40021000 0x500", "sysbus WriteDoubleWord 0x40021008 5",
            "sysbus WriteDoubleWord 0x40022020 0x400000", 'emulation RunFor "0.1"',
            f"usart2 CreateFileBackend @{capture} true",
        ]
        for command, tag in [(1, 32), (4, 33)]:
            for octet in request(command, tag):
                commands.extend([f"usart2 WriteChar {octet}", 'emulation RunFor "0.001"'])
            commands.append('emulation RunFor "0.003"')
        commands.extend([f"usart2 CloseFileBackend @{capture}", "quit"])
        (folder / "probe.resc").write_text("\n".join(commands) + "\n")
        result = subprocess.run([executable, "--disable-gui", "--console", "-p", "probe.resc"],
                                cwd=folder, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, timeout=60)
        if result.returncode or not capture.is_file() or not capture.stat().st_size:
            raise RuntimeError("Renode produced no UART evidence:\n" + result.stdout.decode(errors="replace"))
        received = capture.read_bytes()

    device, remaining = response(received, 1, 32)
    status, extra = response(remaining, 4, 33)
    identity = struct.pack("<4I", 0x58504c54, 0x474, 1, 1) + b"1.0.0-rc.1"
    # STATUS payload contains 116 bytes; 0xff denotes no confirmed slot.
    expected_status = bytes([0, 0, 255]) + bytes(113)
    if device != identity or status != expected_status or extra:
        raise ValueError("G474 device identity or blank-journal STATUS differs from reference")

    print(subprocess.check_output([executable, "--version"], text=True).splitlines()[0])
    print("Uncompressed Boot ELF SHA-256:", hashlib.sha256(firmware).hexdigest())
    print("Fixture: blank 512 KiB flash; model CPUID 0x410fc241, device 0x469, HSI16, DBANK=1, BFB2=0.")
    print("UART2 captured", len(received), "bytes:", received.hex())
    print("PASS DEVICE_INFO request=32 vendor=0x58504c54 product=0x474 component=1 hw=1 boot=1.0.0-rc.1")
    print("PASS STATUS request=33 idle, no confirmed slot, zero attempts, floor, transaction, offsets and digests")
    print("Read-only model; electrical UART, option-byte programming, Flash pulses and power cuts untested.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("elf", nargs="?", type=Path, default=BOOT)
    parser.add_argument("--renode", default="renode")
    args = parser.parse_args()
    run(args.elf, args.renode)
