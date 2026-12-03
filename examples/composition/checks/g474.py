"""Run a composed Nucleo-G474RE ELF in Renode and check the ELF's result in SRAM."""
import argparse
from pathlib import Path
import re
import shutil
import subprocess
import tempfile


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("elf", type=Path)
    parser.add_argument("--board", type=Path, required=True)
    parser.add_argument("--renode", default="renode")
    args = parser.parse_args()
    renode = shutil.which(args.renode)
    if renode is None:
        parser.error(f"Renode executable missing: {args.renode}")
    with tempfile.TemporaryDirectory() as work:
        directory = Path(work)
        shutil.copyfile(args.elf, directory / "app.elf")
        shutil.copyfile(args.board, directory / "board.repl")
        script = """mach create
machine LoadPlatformDescription @board.repl
sysbus LoadELF @app.elf
emulation RunFor "0.005"
sysbus ReadByte `sysbus GetSymbolAddress "xplat_example_complete"`
sysbus ReadWord `sysbus GetSymbolAddress "xplat_example_crc"`
quit
"""
        (directory / "check.resc").write_text(script)
        run = subprocess.run([str(Path(renode).resolve()), "--disable-gui", "--console", "-p", "check.resc"],
                             cwd=directory, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                             stderr=subprocess.STDOUT, text=True, timeout=45)
        values = [int(value, 16) for value in re.findall(r"^0x([\da-fA-F]+)\s*$", run.stdout, re.M)]
        if run.returncode or values != [1, 0xe3b3]:
            raise SystemExit("Expected complete=1 and crc=0xe3b3. Renode output:\n" + run.stdout)
        print(f"Nucleo-G474RE complete={values[0]} crc={values[1]:#06x}")


if __name__ == "__main__":
    main()
