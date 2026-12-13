#!/usr/bin/env python3
"""Observe the verified Zephyr example on the G474 model, including main's actual return."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile


ROOT = Path(__file__).resolve().parents[3]
BOARD = ROOT / "platform/providers/bsp/stm32g474/model/nucleo-g474re.repl"


def observe(image, work):
    files = json.loads((image / "manifest.json").read_bytes())["files"]
    for name in ("app.elf", "build-ir.json"):
        data = (image / name).read_bytes()
        if hashlib.sha256(data).hexdigest() != files[name]:
            raise ValueError(f"{name} changed since verification")
        (work / name).write_bytes(data)
    plan = json.loads((work / "build-ir.json").read_bytes())
    if plan["target"] != "g474-zephyr" or plan["abi"]["part_id"] != "stm32g474ret6":
        raise ValueError("expected the G474 Zephyr example")
    model = BOARD.read_bytes()
    (work / "board.repl").write_bytes(model)
    symbols = subprocess.check_output(["arm-none-eabi-nm", "app.elf"], cwd=work, text=True)
    values = {name: int(value, 16) for value, name in re.findall(
        r"^([0-9a-fA-F]+) [AD] (\w+)$", symbols, re.M)}
    hz = values["CONFIG_SYS_CLOCK_HW_CYCLES_PER_SEC"]
    # Zephyr discards main's int result. Observe R0 before the caller reuses it.
    asm = subprocess.check_output(["arm-none-eabi-objdump", "-d", "app.elf"], cwd=work, text=True)
    sites = re.findall(r"\bbl\s+[0-9a-f]+ <main>\n\s*([0-9a-f]+):", asm)
    if len(sites) != 1:
        raise ValueError("missing or ambiguous Zephyr main call")
    uart = work / "lpuart.bin"
    output, returns_file = work / "registers.txt", work / "main.txt"
    hook = ("System.IO.File.AppendAllText(System.Environment.GetEnvironmentVariable('ZEPHYR_MAIN'), "
            "str(cpu.GetRegister(0)) + System.Environment.NewLine)")

    def sample(value):
        return f'python "System.IO.File.AppendAllText(path, str({value}) + System.Environment.NewLine)"'

    frequency = sample("self.Machine['sysbus.nvic0'].Frequency")
    commands = [
        "mach create", "machine LoadPlatformDescription @board.repl", "sysbus LoadELF @app.elf",
        'python "path = System.Environment.GetEnvironmentVariable(\'ZEPHYR_SAMPLES\')"',
        'python "bus = self.Machine[\'sysbus\']"',
        f'cpu0 AddHook 0x{sites[0]} "{hook}"',
        f"lpuart1 CreateFileBackend @{uart} true", frequency, 'emulation RunFor "0.030"',
        f"lpuart1 CloseFileBackend @{uart}", frequency,
        sample(f"bus.ReadDoubleWord({values['SystemCoreClock']})"),
        sample("bus.ReadDoubleWord(0x40021008)"), sample("bus.ReadDoubleWord(0x4000800c)"), "quit",
    ]
    (work / "run.resc").write_text("\n".join(commands) + "\n")
    result = subprocess.run(["renode", "--disable-gui", "--console", "-p", "run.resc"],
                            env=dict(os.environ, ZEPHYR_SAMPLES=str(output), ZEPHYR_MAIN=str(returns_file)),
                            cwd=work, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, text=True, timeout=45, check=True)
    returns = [int(s, 0) for s in returns_file.read_text().splitlines()] if returns_file.exists() else []
    if returns != [0]:
        raise ValueError(f"expected one successful Zephyr main return, observed {returns}")
    reset, tick, core, cfgr, brr = map(int, output.read_text().splitlines())
    if (reset != plan["hardware"]["clocks"]["cpu"] or not tick == core == hz or
            cfgr & 0x3fff != 0xf or brr != (hz * 256 + 57600) // 115200):
        raise ValueError(f"inconsistent G474 clock setup: {reset}, {tick}, {core}, {cfgr:#x}, {brr}")
    commit = plan["build"]["config"]["sdk_commit"]
    lines = uart.read_text(encoding="ascii").splitlines()
    if lines != [f"*** Booting Zephyr OS build {commit[:12]} ***", "XPlat STM32 received abc"]:
        raise ValueError(f"unexpected LPUART1 output: {lines}")
    return dict(target=plan["target"], level="model", passed=True, exit_code=result.returncode,
                scope="Zephyr boot, clock switch, link frame and LPUART1 bytes",
                application=dict(state="returned", exit_code=returns[0], window_ms=30),
                executor=subprocess.check_output(["renode", "--version"], text=True, timeout=15).splitlines()[0],
                elf_sha256=files["app.elf"], plan_sha256=files["build-ir.json"], sdk_commit=commit,
                model_sha256=hashlib.sha256(model).hexdigest(), reset_hz=reset, systick_hz=tick, core_hz=core,
                rcc_cfgr=cfgr, lpuart_brr=brr, console=lines)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("image", type=Path, help="verified build output's current directory")
    with tempfile.TemporaryDirectory() as directory:
        print(json.dumps(observe(parser.parse_args().image.resolve(strict=True), Path(directory)), indent=2))
