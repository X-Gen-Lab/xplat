"""Run the real G474 HAL/LL and IRQ handlers against bounded software register peers."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys


HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
BOARD = ROOT / "platform/providers/bsp/stm32g474/model/nucleo-g474re.repl"


def exercise(case, folder, cycles):
    source = folder / "consumer"
    source.mkdir(parents=True)
    for name in ("project.json", "component.json"):
        shutil.copyfile(HERE.parent / case / name, source / name)
    shutil.copyfile(HERE / (case + ".c"), source / "app.c")
    out = folder / "out"
    for command in ("configure", "build", "verify"):
        subprocess.run([sys.executable, ROOT / "xplat.py", command, "--project", source / "project.json",
                        "--out-dir", out, *(["--locked"] if command == "build" else [])],
                       check=True, cwd=source, stdout=subprocess.DEVNULL)
    image = out / "current"
    elf = folder / "app.elf"
    shutil.copyfile(image / "app.elf", elf)
    board = BOARD.read_text()
    for name in ("adc1", "spi1", "i2c1"):
        board, count = re.subn(rf"^{name}: .*?\n\n", "", board, flags=re.M | re.S)
        if count != 1:
            raise ValueError(f"{name}: base model changed")
    model = board + "\n" + (HERE / "peers.repl").read_text()
    (folder / "peer.repl").write_text(model)
    symbols = {s: int(a, 16) for a, s in re.findall(r"^(\w+) \w (\w+)$", subprocess.check_output(
        ["arm-none-eabi-nm", elf], text=True), re.M)}
    capture = folder / "registers.txt"
    capture.write_text("")

    def sample(address):
        return (f'python "System.IO.File.AppendAllText(path, str(bus.ReadDoubleWord({address})) '
                '+ System.Environment.NewLine)"')

    commands = ["mach create", "machine LoadPlatformDescription @peer.repl", "sysbus LoadELF @app.elf",
                'python "path = System.Environment.GetEnvironmentVariable(\'REGISTER_SAMPLES\')"',
                'python "bus = self.Machine[\'sysbus\']"',
                'emulation RunFor "0.005"']
    if case == "motor":
        commands.append("sysbus.gpiob OnGPIO 12 true")
        for i in range(1, cycles + 1):
            commands.extend(["sysbus WriteDoubleWord 0x40012c10 1",
                             "nvic0 WriteDoubleWord 0x200 0x02000000", 'emulation RunFor "0.0002"',
                             f"sysbus WriteDoubleWord 0x50000080 {950 if i == 9 else 120}",
                             "nvic0 WriteDoubleWord 0x200 0x40000", 'emulation RunFor "0.0002"'])
            if i in (8, 9):
                commands.extend([sample(0x40012c34), sample(0x40012c44)])
    commands.extend(sample(symbols[field]) for field in ("steps", "xp_app_state", "return_code"))
    (folder / "run.resc").write_text("\n".join(commands + ["quit", ""]))
    result = subprocess.run(["renode", "--disable-gui", "--console", "-p", "run.resc"], cwd=folder, text=True,
                            env=dict(os.environ, REGISTER_SAMPLES=str(capture)),
                            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=90)
    (folder / "monitor.log").write_text(result.stdout)
    values = [int(value) for value in capture.read_text().splitlines()]
    if (result.returncode or values[-3:] != [cycles, 2, 0] or len(values) != (7 if case == "motor" else 3)
            or (case == "motor" and (values[0] != 32 or not values[1] & 0x8000 or values[2] or values[3] & 0x8000))):
        raise ValueError(f"{case}: model result {values}, process {result.returncode}\n{result.stdout[-1300:]}")
    print(json.dumps(dict(case=case, observations=values, elf=hashlib.sha256(elf.read_bytes()).hexdigest(),
                          model=hashlib.sha256(model.encode()).hexdigest(), scope="register model")), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, type=Path)
    options = parser.parse_args()
    for key, count in (("buses", 6), ("fdcan", 2), ("motor", 13)):
        exercise(key, options.out.resolve() / key, count)
