"""Read bounded, map-checked application objects after CPU model execution."""
import re
import shutil
import subprocess


from xplat_engine.verification.process import observer_output, run_observer

def linked_ram_address(plan, link_map, name, width):
    # The GNU backend uses one section per C data object. Require the link map's
    # input-section extent and its exported symbol to agree before reading RAM.
    pattern = (rf"(?m)^ [.]s?(?:bss|data)[.]{re.escape(name)}\s+0x([0-9a-fA-F]+)\s+"
               rf"0x([0-9a-fA-F]+)\s+[^\n]+\n[ \t]+0x([0-9a-fA-F]+)[ \t]+{re.escape(name)}$")
    matches = re.findall(pattern, link_map)
    if len(matches) != 1:
        raise ValueError(f"{name}: model probe needs a unique linked C data object")
    start, size, address = (int(value, 16) for value in matches[0])
    if start != address or width // 8 > size or not any(
            region.get("usage") == "sram" and region["origin"] <= start and
            start + size <= region["origin"] + region["size"] for region in plan["hardware"]["memory"].values()):
        raise ValueError(f"{name}: model probe exceeds the linked RAM object")
    return address


def observe(plan, image, env, model, scope, *, vector=None):
    test = plan["test"]
    probes = test.get("probes")
    if not isinstance(probes, dict) or not 1 <= len(probes) <= 16:
        raise ValueError("expected between one and sixteen symbol probes")
    commands = ["mach create", "machine LoadPlatformDescription @board.repl",
                "sysbus LoadELF @app.elf", 'emulation RunFor "0.041"' if vector is not None else 'emulation RunFor "0.002"']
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
    if vector is not None:
        commands.append("cpu0 VectorTableOffset")
    renode = shutil.which("renode", path=env["PATH"])
    if not renode:
        raise ValueError("renode executable required for Renode model execution")
    stage = image.parent
    work = stage / "symbol-model"
    work.mkdir()
    shutil.copyfile(stage / model, work / "board.repl")
    shutil.copyfile(image / "app.elf", work / "app.elf")
    (work / "test.resc").write_text("\n".join([*commands, "quit", ""]))
    result = run_observer([renode, "--disable-gui", "--console", "-p", "test.resc"], cwd=work,
                            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            text=True, timeout=45)
    actual = [int(v, 16) for v in re.findall(r"^0x([0-9a-fA-F]+)\s*$", result.stdout, re.M)]
    if vector is not None and (not actual or actual.pop() != vector):
        raise ValueError("Cortex-M VTOR differs from linked vector base")
    if result.returncode or actual != list(expected.values()):
        raise ValueError(f"Renode model exit {result.returncode}, symbols {list(expected)}: "
                         f"expected {list(expected.values())}, observed {actual}\n{result.stdout[-1800:]}")
    version = observer_output([renode, "--version"], env=env, text=True, timeout=15).splitlines()[0]
    return {"passed": True, "level": "model", "scope": scope, "executor": version,
            "exit_code": result.returncode, "symbols": dict(zip(expected, actual))}
