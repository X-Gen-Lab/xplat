"""Check software-configured divisors and separately capture both G474 UARTs in Renode."""
import argparse
from pathlib import Path
import re
import shutil
import subprocess
import tempfile


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("elf", type=Path)
    parser.add_argument("--board", required=True, type=Path)
    parser.add_argument("--renode", default="renode")
    parser.add_argument("--expected-bytes", nargs=2, type=int, default=[0x4d, 0x44])
    parser.add_argument("--expected-divisors", nargs=2, type=int, default=[278, 139])
    args = parser.parse_args()
    program = shutil.which(args.renode)
    if not program:
        parser.error("Renode executable missing")
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        shutil.copyfile(args.elf, root / "app.elf")
        shutil.copyfile(args.board, root / "board.repl")
        script = ['mach create', 'machine LoadPlatformDescription @board.repl', 'sysbus LoadELF @app.elf',
                  f'usart1 CreateFileBackend @{root}/uart1.bin true', f'usart2 CreateFileBackend @{root}/uart2.bin true',
                  'emulation RunFor "0.005"', 'sysbus ReadDoubleWord 0x4001380c',
                  'sysbus ReadDoubleWord 0x4000440c', 'quit']
        (root / "probe.resc").write_text("\n".join(script) + "\n")
        result = subprocess.run([program, "--disable-gui", "--console", "-p", "probe.resc"],
                                cwd=root, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, text=True, timeout=60)
        divisors = [int(s, 16) for s in re.findall(r"^0x([0-9a-fA-F]+)\s*$", result.stdout, re.M)]
        expected = (args.expected_divisors, [bytes([value]) for value in args.expected_bytes])
        captures = [root / f"uart{i}.bin" for i in (1, 2)]
        if result.returncode or not all(path.is_file() for path in captures):
            raise SystemExit("Renode failed to produce UART captures\n" + result.stdout)
        payloads = [path.read_bytes() for path in captures]
        if (divisors, payloads) != expected:
            raise SystemExit(f"unexpected {divisors=} {payloads=}\n" + result.stdout)
        print("USART1/USART2", [v.hex() for v in payloads], "BRR", divisors)


if __name__ == "__main__":
    main()
