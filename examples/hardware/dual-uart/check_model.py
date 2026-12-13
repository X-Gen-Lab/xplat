"""Check software-configured divisors and separately capture both G474 UARTs in Renode."""
import argparse
import json
import os
from pathlib import Path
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
    parser.add_argument("--outcome", nargs=2, type=int, required=True, help="linked state and exit status addresses")
    args = parser.parse_args()
    program = shutil.which(args.renode)
    if not program:
        parser.error("Renode executable missing")
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        shutil.copyfile(args.elf, root / "app.elf")
        shutil.copyfile(args.board, root / "board.repl")
        script = ['python "capture_dir = System.Environment.GetEnvironmentVariable(\'XPLAT_RENODE_CAPTURE\')"',
                  'mach create', 'machine LoadPlatformDescription @board.repl', 'sysbus LoadELF @app.elf',
                  f'usart1 CreateFileBackend @{root}/uart1.bin true', f'usart2 CreateFileBackend @{root}/uart2.bin true',
                  'emulation RunFor "0.005"']
        # Console logs can interleave within a monitor value. Record each BRR on a separate channel.
        registers = []
        for port, address in enumerate((0x4001380c, 0x4000440c, *args.outcome), start=1):
            reading = root / f"uart{port}.brr"
            registers.append(reading)
            script.extend([
                f"python \"brr_file = System.IO.Path.Combine(capture_dir, '{reading.name}')\"",
                f"python \"brr = self.Machine['sysbus'].ReadDoubleWord({address})\"",
                'python "System.IO.File.WriteAllText(brr_file, str(brr))"',
            ])
        script.append('quit')
        (root / "probe.resc").write_text("\n".join(script) + "\n")
        result = subprocess.run([program, "--disable-gui", "--console", "-p", "probe.resc"],
                                cwd=root, env=dict(os.environ, XPLAT_RENODE_CAPTURE=str(root)),
                                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, text=True, timeout=60)
        expected = (args.expected_divisors, [bytes([value]) for value in args.expected_bytes])
        captures = [root / f"uart{i}.bin" for i in (1, 2)]
        missing = [path.name for path in captures + registers if not path.is_file()]
        if result.returncode or missing:
            raise SystemExit(f"Renode capture failure (exit {result.returncode}, missing {missing})\n" + result.stdout)
        first, second, state, status = [int(path.read_text(encoding="ascii"), 10) for path in registers]
        divisors = [first, second]
        payloads = [path.read_bytes() for path in captures]
        if (divisors, payloads) != expected:
            raise SystemExit(f"unexpected {divisors=} {payloads=}\n" + result.stdout)
        print(json.dumps(dict(uart=[v.hex() for v in payloads], divisors=divisors, state=state, status=status)))


if __name__ == "__main__":
    main()
