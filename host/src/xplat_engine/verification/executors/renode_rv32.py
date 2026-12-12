"""Observe integer symbols in the CH32V203 RV32 CPU and memory model."""
import re
import shutil
import subprocess


from xplat_engine.verification.process import observer_output, program_identity, run_observer
from xplat_engine.verification.fixture import model_access

def linked_ram_address(plan, link_map, name, width):
    # The GNU backend uses one section per C data object. Require the link map's
    # input-section extent and its exported symbol to agree before reading RAM.
    pattern = (rf"(?m)^ [.]s?(?:bss|data)[.]{re.escape(name)}\s+0x([0-9a-fA-F]+)\s+"
               rf"0x([0-9a-fA-F]+)\s+[^\n]+\n[ \t]+0x([0-9a-fA-F]+)[ \t]+{re.escape(name)}$")
    matches = re.findall(pattern, link_map)
    if len(matches) != 1:
        raise ValueError(f"{name}: RV32 probe needs a unique linked C data object")
    start, size, address = (int(value, 16) for value in matches[0])
    if start != address or width // 8 > size or not any(
            region.get("usage") == "sram" and region["origin"] <= start and
            start + size <= region["origin"] + region["size"] for region in plan["hardware"]["memory"].values()):
        raise ValueError(f"{name}: RV32 probe exceeds the linked RAM object")
    return address


def tool_identity(plan, env):
    return program_identity(env, "renode")


def execute(plan, image, platform_root, env):
    model_access(plan, ("ch32v203c8t6-flash-ref", "cpu-memory-v1"))
    test = plan["test"]
    model = "platform/platform/providers/bsp/ch32v203/model/cpu-memory.repl"
    if test.get("files") != {"model": model}:
        raise ValueError("expected the registered CH32 CPU/memory model")
    probes = test.get("probes")
    if not isinstance(probes, dict) or not 1 <= len(probes) <= 16:
        raise ValueError("expected between one and sixteen symbol probes")
    commands = ["mach create", "machine LoadPlatformDescription @board.repl",
                "sysbus LoadELF @app.elf", 'emulation RunFor "0.002"']
    link_map = (image / "link.map").read_text()
    expected = {}
    for name, constraint in sorted(probes.items()):
        if not re.fullmatch(r"[A-Za-z_][A-Za-z_0-9]*", name) or not isinstance(constraint, list) or len(constraint) != 2:
            raise ValueError("invalid symbol probe")
        width, value = constraint
        getters = {8: "ReadByte", 16: "ReadWord", 32: "ReadDoubleWord"}
        if type(width) is not int or width not in getters or type(value) is not int or not 0 <= value < 2**width:
            raise ValueError(f"invalid width or value for {name}")
        address = linked_ram_address(plan, link_map, name, width)
        commands.append(f"sysbus {getters[width]} 0x{address:x}")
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
    result = run_observer([renode, "--disable-gui", "--console", "-p", "test.resc"], cwd=work,
                            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            text=True, timeout=45)
    actual = [int(v, 16) for v in re.findall(r"^0x([0-9a-fA-F]+)\s*$", result.stdout, re.M)]
    if result.returncode or actual != list(expected.values()):
        raise ValueError(f"RV32 model exit {result.returncode}, symbols {list(expected)}: "
                         f"expected {list(expected.values())}, observed {actual}\n{result.stdout[-1800:]}")
    version = observer_output([renode, "--version"], env=env, text=True, timeout=15).splitlines()[0]
    return {"passed": True, "level": "model", "scope": "RV32IMAC CPU and memory", "executor": version,
            "exit_code": result.returncode, "symbols": dict(zip(expected, actual))}
