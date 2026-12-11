"""Replay a bounded, locked series of octet fragments over pipes or MCU UART models."""
import hashlib
import json
import os
from pathlib import Path
import re
import select
import shutil
import subprocess
import tempfile
import time

from xplat_engine.executors import program_identity
from xplat_engine.executors.link_avr import compile_probe, tool_identity as simavr_identity
from xplat_engine.link_probes import probe_file
from xplat_engine.fixture import model_access
from xplat_engine.manifest import read_document


def steps_for(plan, image):
    key = plan["test"].get("files", {}).get("vectors")
    if not isinstance(key, str) or key not in plan["inputs"]:
        raise ValueError("stream-vectors requires a locked vectors file")
    source = image.parent / key
    if source.stat().st_size > 65536:
        raise ValueError("stream vectors exceed 64 KiB")
    if hashlib.sha256(source.read_bytes()).hexdigest() != plan["inputs"][key]:
        raise ValueError("changed stream vectors")
    corpus = read_document(source)
    steps = corpus.get("steps") if isinstance(corpus, dict) else None
    if not isinstance(corpus, dict) or set(corpus) != {"schema", "steps"} or type(corpus["schema"]) is not int or corpus["schema"] != 1 or not (
            isinstance(steps, list) and 1 <= len(steps) <= 32):
        raise ValueError("expected stream vectors schema 1 with 1..32 steps")
    for step in steps:
        if (not isinstance(step, dict) or set(step) != {"input", "wait_ms", "output"}
                or not all(isinstance(step[k], str) and re.fullmatch(r"(?:[0-9a-f]{2}){0,64}", step[k])
                           for k in ("input", "output")) or not step["input"]
                or type(step["wait_ms"]) is not int or not 1 <= step["wait_ms"] <= 2000):
            raise ValueError("invalid stream vector octets or wait_ms")
    if sum(s["wait_ms"] for s in steps) > 5000:
        raise ValueError("stream vectors exceed 5000 ms total wait")
    return steps


def posix_capture(steps, elf, env):
    captures = []
    with subprocess.Popen([elf], cwd=elf.parent, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE) as proc:
        try:
            for step in steps:
                proc.stdin.write(bytes.fromhex(step["input"]))
                proc.stdin.flush()
                end = time.monotonic() + step["wait_ms"] / 1000
                output = bytearray()
                while True:
                    timeout = end - time.monotonic()
                    if timeout <= 0 or not select.select([proc.stdout], [], [], timeout)[0]:
                        break
                    block = os.read(proc.stdout.fileno(), 65 - len(output))
                    if not block:
                        raise ValueError("stream consumer exited during replay")
                    output.extend(block)
                    if len(output) > 64:
                        raise ValueError("stream consumer exceeded the output limit")
                captures.append(output.hex())
            proc.stdin.close()
            status = proc.wait(timeout=5)
            trailing = select.select([proc.stdout], [], [], 0)[0] and os.read(proc.stdout.fileno(), 1)
            if status or trailing:
                raise ValueError("unexpected stream output or exit on EOF")
        finally:
            if proc.poll() is None:
                proc.kill()
    return captures


def model_capture(runner, steps, plan, image, env):
    with tempfile.TemporaryDirectory(prefix="xplat-stream-") as tmp:
        work = Path(tmp)
        elf = image / "app.elf"
        if runner == "simavr":
            source = probe_file(plan, image, "probe", "ports/avr/uart_sim.c")
            executable = work / "probe"
            compile_probe(source, executable, env)
            records = bytearray()
            for step in steps:
                data = bytes.fromhex(step["input"])
                records.extend(step["wait_ms"].to_bytes(2, "big") + len(data).to_bytes(2, "big") + data)
            output = subprocess.check_output([executable, elf, "--timed-replay"], input=records, env=env,
                                             timeout=60).decode()
            return [line[8:] for line in output.splitlines() if line.startswith("capture ")]
        board = probe_file(plan, image, "board", "ports/g474/simulation/nucleo-g474re.repl")
        shutil.copy2(board, work / "board.repl")
        shutil.copy2(elf, work / "app.elf")
        commands = ["mach create", "machine LoadPlatformDescription @board.repl", "sysbus LoadELF @app.elf",
                    'emulation RunFor "0.01"']
        for index, step in enumerate(steps):
            capture = json.dumps(str(work / f"uart-{index}.bin"))
            commands.append(f"usart2 CreateFileBackend {capture} true")
            for octet in bytes.fromhex(step["input"]):
                commands.extend([f"usart2 WriteChar {octet}", 'emulation RunFor "0.001"'])
            commands.extend([f'emulation RunFor "{step["wait_ms"] / 1000:.3f}"',
                             f"usart2 CloseFileBackend {capture}"])
        run = subprocess.run(["renode", "--disable-gui", "--console", "-p"], cwd=work, env=env,
                             input="\n".join([*commands, "quit", ""]), text=True,
                             capture_output=True, check=True, timeout=60)
        result = []
        for index in range(len(steps)):
            capture_file = work / f"uart-{index}.bin"
            if not capture_file.is_file():
                raise ValueError(f"Renode missing UART observation {index}: {run.stdout[-1000:]}")
            with capture_file.open("rb") as captured:
                output = captured.read(65)
            if len(output) > 64:
                raise ValueError("stream consumer exceeded the output limit")
            result.append(output.hex())
        return result


def tool_identity(plan, env):
    runner = plan["test"].get("runner")
    if runner == "simavr":
        return simavr_identity(plan, env)
    if runner == "renode":
        return program_identity(env, "renode")
    return {}


def execute(plan, image, platform_root, env):
    runner = plan["test"].get("runner")
    roles = {"posix": {"vectors"}, "simavr": {"vectors", "probe"}, "renode": {"vectors", "board"}}
    if (set(plan["test"]) - {"fixture"} != {"executor", "runner", "files"} or not isinstance(runner, str) or runner not in roles
            or set(plan["test"].get("files", {})) != roles[runner]):
        raise ValueError("stream-vectors expects posix, simavr or renode and its locked input roles")
    if runner == "simavr":
        model_access(plan, ("atmega328p-16mhz-ref", "contract-v1"), peer=("uart.USART0",), clocks=(("cpu", 16000000),))
    elif runner == "renode":
        model_access(plan, ("nucleo-g474re", "contract-v1"), peer=("uart.USART2",),
                     clocks=(("cpu", 16000000), ("apb1", 16000000)))
    steps = steps_for(plan, image)
    captures = (posix_capture(steps, image / "app.elf", env) if runner == "posix"
                else model_capture(runner, steps, plan, image, env))
    expected = [step["output"] for step in steps]
    if captures != expected:
        raise ValueError(f"{runner} stream outputs {captures}, expected {expected}")
    return {"passed": True, "level": "host" if runner == "posix" else "model", "runner": runner,
            "vectors_sha256": plan["inputs"][plan["test"]["files"]["vectors"]], "captures": captures}
