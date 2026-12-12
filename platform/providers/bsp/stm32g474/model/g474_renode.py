"""Observe UART frames, a discarded timed-out prefix, and GPIOA5 on one G474 boot."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[5]
MODEL = Path(__file__).with_name("nucleo-g474re.repl")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("elf", type=Path)
    parser.add_argument("--board", type=Path, default=MODEL)
    parser.add_argument("--vectors", type=Path, default=ROOT / "tests/vectors/link-v1.json")
    parser.add_argument("--renode", default="renode")
    args = parser.parse_args()
    corpus = args.vectors.read_bytes()
    vectors = json.loads(corpus)["vectors"]
    canonical = bytes.fromhex(next(case["wire"] for case in vectors if case["id"] == "abc"))
    cases = [(v["id"], [bytes.fromhex(v["wire"])], v["payload"] is not None) for v in vectors]
    cases.extend([("stale-prefix", [canonical[:2], canonical[2:]], False),
                  ("after-timeout", [canonical], True)])
    print("ELF", hashlib.sha256(args.elf.read_bytes()).hexdigest())
    print("vectors", hashlib.sha256(corpus).hexdigest())
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp)
        shutil.copyfile(args.board, path / "board.repl")
        shutil.copyfile(args.elf, path / "app.elf")
        # Renode logs and the interactive monitor can interleave inside a printed register value.
        commands = [
            'python "gpio_dir = System.Environment.GetEnvironmentVariable(\'XPLAT_RENODE_CAPTURE\')"',
            'mach create', 'machine LoadPlatformDescription @board.repl',
            'sysbus LoadELF @app.elf', 'emulation RunFor "0.01"',
        ]
        for index, (_, fragments, _) in enumerate(cases):
            output = path / f"{index}.bin"
            commands.append(f"usart2 CreateFileBackend @{output} true")
            for i, fragment in enumerate(fragments):
                if i:
                    commands.append('emulation RunFor "0.15"')
                for octet in fragment:
                    commands.extend([f"usart2 WriteChar {octet}", 'emulation RunFor "0.001"'])
            commands.extend([
                'emulation RunFor "0.002"', f"usart2 CloseFileBackend @{output}",
                f"python \"gpio_file = System.IO.Path.Combine(gpio_dir, 'gpio-{index}.txt')\"",
                "python \"System.IO.File.WriteAllText(gpio_file, str(self.Machine['sysbus'].ReadDoubleWord(0x48000014)))\"",
            ])
        commands.append("quit")
        (path / "test.resc").write_text("\n".join(commands) + "\n")
        result = subprocess.run([args.renode, "--disable-gui", "--console", "-p", "test.resc"],
                                cwd=path, env=dict(os.environ, XPLAT_RENODE_CAPTURE=str(path)),
                                capture_output=True, text=True, timeout=75, check=True)
        gpio_readings = [path / f"gpio-{index}.txt" for index in range(len(cases))]
        if not all(reading.is_file() for reading in gpio_readings):
            raise RuntimeError("missing GPIO observations: " + result.stdout)
        level = 0
        for index, (name, fragments, accepted) in enumerate(cases):
            got = (path / f"{index}.bin").read_bytes()
            expected = b"".join(fragments) if accepted else b""
            level ^= int(accepted)
            gpio = (int(gpio_readings[index].read_text()) >> 5) & 1
            if got != expected or gpio != level:
                raise RuntimeError(f"{name}: got [{got.hex()}], GPIO={gpio}, "
                                   f"expected [{expected.hex()}], GPIO={level}")
            print(f"PASS {name}: echo=[{got.hex(' ')}] GPIOA5={gpio}")
    print("PASS FreeRTOS IRQ/notification session, fragment timeout and recovery")


if __name__ == "__main__":
    main()
