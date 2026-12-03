"""Observe UART frames, a discarded timed-out prefix, and GPIOA5 on one G474 boot."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[2]
MODEL = ROOT / "ports/g474/simulation/nucleo-g474re.repl"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("elf", type=Path)
    parser.add_argument("--renode", default="renode")
    args = parser.parse_args()
    corpus = (ROOT / "tests/vectors/link-v1.json").read_bytes()
    vectors = json.loads(corpus)["vectors"]
    canonical = bytes.fromhex(next(case["wire"] for case in vectors if case["id"] == "abc"))
    cases = [(v["id"], [bytes.fromhex(v["wire"])], v["payload"] is not None) for v in vectors]
    cases.extend([("stale-prefix", [canonical[:2], canonical[2:]], False),
                  ("after-timeout", [canonical], True)])
    print("ELF", hashlib.sha256(args.elf.read_bytes()).hexdigest())
    print("vectors", hashlib.sha256(corpus).hexdigest())
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp)
        shutil.copyfile(MODEL, path / "board.repl")
        shutil.copyfile(args.elf, path / "app.elf")
        commands = ["mach create", "machine LoadPlatformDescription @board.repl",
                    "sysbus LoadELF @app.elf", 'emulation RunFor "0.01"']
        for index, (_, fragments, _) in enumerate(cases):
            output = path / f"{index}.bin"
            commands.append(f"usart2 CreateFileBackend @{output} true")
            for i, fragment in enumerate(fragments):
                if i:
                    commands.append('emulation RunFor "0.15"')
                for octet in fragment:
                    commands.extend([f"usart2 WriteChar {octet}", 'emulation RunFor "0.001"'])
            commands.extend(['emulation RunFor "0.002"', f"usart2 CloseFileBackend @{output}",
                             "sysbus ReadDoubleWord 0x48000014"])
        commands.append("quit")
        (path / "test.resc").write_text("\n".join(commands) + "\n")
        result = subprocess.run([args.renode, "--disable-gui", "--console", "-p", "test.resc"],
                                cwd=path, capture_output=True, text=True, timeout=75, check=True)
        levels = re.findall(r"^0x([0-9A-Fa-f]+)\s*$", result.stdout, re.M)
        if len(levels) != len(cases):
            raise RuntimeError("missing GPIO observations: " + result.stdout)
        level = 0
        for index, (name, fragments, accepted) in enumerate(cases):
            got = (path / f"{index}.bin").read_bytes()
            expected = b"".join(fragments) if accepted else b""
            level ^= int(accepted)
            gpio = (int(levels[index], 16) >> 5) & 1
            if got != expected or gpio != level:
                raise RuntimeError(f"{name}: got [{got.hex()}], GPIO={gpio}, "
                                   f"expected [{expected.hex()}], GPIO={level}")
            print(f"PASS {name}: echo=[{got.hex(' ')}] GPIOA5={gpio}")
    print("PASS FreeRTOS IRQ/notification session, fragment timeout and recovery")


if __name__ == "__main__":
    main()
