#!/usr/bin/env python3
"""Boot the unpatched reference ELF and query its UART on an erased G474 model.

The base board models a Cortex-M CPU, UART, SysTick, GPIO and watchdog.
This read-only probe supplies the missing G474 identity, RCC, option-byte and
idle-controller register values. It does not model Flash programming pulses.
"""
import argparse
import gzip
import hashlib
import json
from pathlib import Path
import shutil
import struct
import sys
import subprocess
import tempfile
import zlib


ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))

from xplat_engine.resolver.devices import resolve_hardware
from xplat_engine.model.fixture import declaration
from xplat_engine.verification.fixture import model_access
from xplat_engine.model.manifest import Inputs

FIXTURE = Path(__file__).with_name("renode-fixture.json")
BOARD = ROOT / "platform/providers/bsp/stm32g474/model/nucleo-g474re.repl"
BOOT = ROOT / "engineering/records/g474boot/boot.elf.gz"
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


def model_setup(raw):
    spec = json.loads(raw)
    if set(spec) != {"board", "revision", "test", "firmware_claims", "reset_registers"}:
        raise ValueError("unexpected G474 startup fixture fields")
    target = {"board": spec["board"], "revision": spec["revision"], "id": "g474boot-reference",
              "hardware_claims": spec["firmware_claims"]}
    test = spec["test"]
    if test.get("executor") != "g474boot-status":
        raise ValueError("wrong G474 boot fixture executor")
    plan = resolve_hardware({}, target, {}, Inputs(ROOT, ROOT), fixture=declaration(test))
    model_access(dict(plan, **target, test=test), ("nucleo-g474re", "contract-v1"), peer=("uart.USART2",),
                 clocks=(("cpu", 16000000), ("apb1", 16000000)))
    flash = plan["hardware"]["memory"]["flash"]
    # Only these named, missing model facts may be established before the CPU starts.
    # Code/RAM, PC, status, and flash contents are outside this register table.
    registers = {"DBGMCU_IDCODE": (0xe0042000, 32), "FLASH_SIZE_KIB": (0x1fff75e0, 16),
                 "RCC_CR": (0x40021000, 32), "RCC_CFGR": (0x40021008, 32), "FLASH_OPTR": (0x40022020, 32)}
    values = spec["reset_registers"]
    if set(values) != set(registers) | {"CPUID"} or any(type(v) is not int or not 0 <= v <= 0xffffffff
                                                       for v in values.values()):
        raise ValueError("invalid G474 reset-register fixture")
    if values["FLASH_SIZE_KIB"] * 1024 != flash["size"]:
        raise ValueError("G474 modeled flash size differs from the selected part")
    commands = [f'sysbus SetHookAfterPeripheralRead nvic0 "if offset == 0xd00: value = {values["CPUID"]:#x}"']
    for name, (address, width) in registers.items():
        size = "Word" if width == 16 else "DoubleWord"
        commands.append(f"sysbus Write{size} {address:#x} {values[name]:#x}")
    return plan["verification"], flash, commands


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
    fixture = FIXTURE.read_bytes()
    permissions, flash, reset = model_setup(fixture)
    template = BOARD.read_text()
    if template.count(RCC_MODEL) != 1:
        raise ValueError("unexpected base board RCC model")
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        boot = folder / "boot.elf"
        boot.write_bytes(firmware)
        (folder / "board.repl").write_text(template.replace(RCC_MODEL, REGISTERS))
        (folder / "erased.bin").write_bytes(b"\xff" * flash["size"])
        capture = folder / "uart.bin"
        commands = [
            "mach create", "machine LoadPlatformDescription @board.repl",
            f"sysbus LoadBinary @erased.bin {flash['origin']:#x}", "sysbus LoadELF @boot.elf",
            f"cpu0 VectorTableOffset {flash['origin']:#x}", *reset, 'emulation RunFor "0.1"',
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
    print("Startup fixture SHA-256:", hashlib.sha256(fixture).hexdigest())
    print("Board model SHA-256:", hashlib.sha256(template.encode()).hexdigest())
    print("Model assumptions:", json.dumps(json.loads(fixture)["reset_registers"], sort_keys=True))
    print("Model fixture permissions:", json.dumps(permissions, sort_keys=True))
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
