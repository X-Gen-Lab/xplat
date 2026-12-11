"""Observe integer symbols in the CH32V203 RV32 CPU and memory model."""
from pathlib import Path
import re
import shutil
import subprocess


def execute(plan, image, platform_root, env):
    test = plan["test"]
    model = "platform/providers/hardware/ch32v203/cpu-memory.repl"
    if test.get("files") != {"model": model}:
        raise ValueError("expected the registered CH32 CPU/memory model")
    probes = test.get("probes")
    if not isinstance(probes, dict) or not 1 <= len(probes) <= 16:
        raise ValueError("expected between one and sixteen symbol probes")
    commands = ["mach create", "machine LoadPlatformDescription @board.repl",
                "sysbus LoadELF @app.elf", 'emulation RunFor "0.002"']
    expected = {}
    for name, constraint in sorted(probes.items()):
        if not re.fullmatch(r"[A-Za-z_][A-Za-z_0-9]*", name) or not isinstance(constraint, list) or len(constraint) != 2:
            raise ValueError("invalid symbol probe")
        width, value = constraint
        getters = {8: "ReadByte", 16: "ReadWord", 32: "ReadDoubleWord"}
        if type(width) is not int or width not in getters or type(value) is not int or not 0 <= value < 2**width:
            raise ValueError(f"invalid width or value for {name}")
        commands.append(f'sysbus {getters[width]} `sysbus GetSymbolAddress "{name}"`')
        expected[name] = value
    renode = shutil.which("renode", path=env["PATH"])
    if not renode:
        raise ValueError("renode executable required for RV32 model execution")
    stage = image.parent
    work = stage / "rv32-model"
    work.mkdir()
    shutil.copyfile(stage / model, work / "board.repl")
    shutil.copyfile(image / "app.elf", work / "app.elf")
    (work / "test.resc").write_text("\n".join([*commands, "quit", ""]))
    result = subprocess.run([renode, "--disable-gui", "--console", "-p", "test.resc"], cwd=work,
                            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            text=True, timeout=45)
    actual = [int(v, 16) for v in re.findall(r"^0x([0-9a-fA-F]+)\s*$", result.stdout, re.M)]
    if result.returncode or actual != list(expected.values()):
        raise ValueError(f"RV32 symbols {list(expected)}: expected {list(expected.values())}, observed {actual}\n{result.stdout[-1800:]}")
    version = subprocess.check_output([renode, "--version"], text=True).splitlines()[0]
    return {"passed": True, "level": "model", "scope": "RV32IMAC CPU and memory", "executor": version, "symbols": expected}
