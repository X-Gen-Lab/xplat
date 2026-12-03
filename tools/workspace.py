"""Create a Host consumer project and inspect the toolchain/board catalogue."""
import argparse
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
import tempfile

import xplat
from tools.locked_targets import KERNEL_PACKAGE, REVISION, RUNTIME_OUTPUTS, TARGETS


def target_rows():
    for target, (board, execution, _, _, _) in TARGETS.items():
        variants = "demo,runtime" if target in RUNTIME_OUTPUTS else "demo"
        yield target, board, REVISION, execution, "platform-owned", variants
    registry = json.loads((xplat.ROOT / "hardware/reference-boards.json").read_bytes())
    for board in registry["boards"]:
        if board["part"] == "esp32s3":
            yield "esp32s3", board["id"], board["revision"], "ESP-IDF", "native-owned", "IDF project"


def show_catalog(kind):
    if kind == "target":
        print("target\tboard\trevision\texecution\tbuild owner\tvariants")
        for row in target_rows():
            print(*row, sep="\t")
    else:
        boards = {}
        for target, board, revision, backend, owner, _ in target_rows():
            boards.setdefault((board, revision, owner), []).append(f"{target} ({backend})")
        print("board\trevision\tbuild owner\ttargets")
        for (board, rev, owner), targets in boards.items():
            print(board, rev, owner, ", ".join(targets), sep="\t")


def init_project(directory, name):
    template = xplat.ROOT / "examples/host.json"
    project = json.loads(template.read_bytes(), object_pairs_hook=xplat.unique_keys)
    directory = directory.resolve()
    if name is None:
        inferred = re.sub(r"[^a-z0-9-]+", "-", directory.name.lower()).strip("-")
        name = inferred[:48] if inferred[:1].isalpha() else "host-project"
    project["name"] = name
    xplat.resolve(project, xplat.load_catalog(xplat.ROOT))
    directory.mkdir(parents=True, exist_ok=True)
    output = directory / "project.json"
    with tempfile.NamedTemporaryFile(dir=directory, delete=False) as draft:
        source = Path(draft.name)
        try:
            draft.write(xplat.encoded(project))
            draft.flush()
            os.link(source, output)
        finally:
            source.unlink(missing_ok=True)
    print(f"Created {output}")


def doctor(target):
    if target == "esp32s3":
        installed = os.environ.get("IDF_PATH")
        entry = Path(installed) / "tools/idf.py" if installed else None
        programs = {"idf": str(entry) if entry and entry.is_file() else "idf.py",
                    "cmake": "cmake", "ninja": "ninja", "gcc": "xtensa-esp-elf-gcc"}
        expected = "xtensa-esp"
    else:
        expected = TARGETS[target][3]
        programs = {"make": "make", "gcc": "gcc"}
        if target == "avr":
            programs.update(gcc=os.getenv("AVR_CC", "avr-gcc"), size=os.getenv("AVR_SIZE", "avr-size"),
                            objcopy=os.getenv("AVR_OBJCOPY", "avr-objcopy"))
        elif target != "host":
            prefix = os.environ.get("CROSS", "arm-none-eabi-")
            programs.update({tool: prefix + tool for tool in ("gcc", "size", "objcopy")})
    ready = True
    for role, name in programs.items():
        path = shutil.which(name)
        if not path:
            print(f"MISSING {role}: {name}")
            ready = False
            continue
        print(f"FOUND {role}: {path}")
        if role == "gcc":
            probe = subprocess.run([path, "-dumpmachine"], capture_output=True, text=True, timeout=5)
            triple = probe.stdout.strip()
            valid = triple.startswith(expected) and (target != "host" or "linux" in triple)
            if probe.returncode or not valid:
                print(f"MISMATCH compiler target {triple!r}, expected {expected}")
                ready = False
            else:
                print(f"COMPILER {triple}")
    if target == "host" and (sys.platform != "linux" or platform.machine() != "x86_64"):
        print("MISMATCH Host backend requires Linux x86_64")
        ready = False
    if target == "g474-freertos" and not (xplat.ROOT / KERNEL_PACKAGE).is_file():
        print(f"MISSING FreeRTOS source archive: {KERNEL_PACKAGE}")
        ready = False
    return 0 if ready else 1


def main(argv):
    parser = argparse.ArgumentParser(prog="xplat")
    commands = parser.add_subparsers(dest="command", required=True)
    init = commands.add_parser("init", help="create a Host project")
    init.add_argument("directory", nargs="?", type=Path, default=Path("."))
    init.add_argument("--name")
    check = commands.add_parser("doctor", help="check build tools in the current environment")
    check.add_argument("--target", choices=(*TARGETS, "esp32s3"), default="host")
    for key in ("board", "target"):
        commands.add_parser(key).add_argument("action", choices=("list",))
    args = parser.parse_args(argv)
    try:
        if args.command == "doctor":
            return doctor(args.target)
        if args.command == "init":
            init_project(args.directory, args.name)
        else:
            show_catalog(args.command)
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 1
    return 0
