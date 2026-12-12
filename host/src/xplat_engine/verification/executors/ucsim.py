"""Replay bounded memory fixtures at symbol breakpoints in the uCsim 8052 model."""
import hashlib
from pathlib import Path
import re
import subprocess

from xplat_engine.verification.process import model_program, observer_output, program_identity, run_observer
from xplat_engine.verification.fixture import model_access

SPACES = {
    "data":  ("", "iram", {"DSEG", "OSEG"}),
    "idata": ("", "iram", {"ISEG"}),
    "xdata": ("D", "xram", {"XSEG", "XISEG"}),
}
AREA = re.compile(r"^(\w+)\s+[0-9A-Fa-f]+\s+[0-9A-Fa-f]+\s+=\s*\d+\. bytes")


def symbol(link_map, prefix, name, areas=()):
    if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name):
        raise ValueError(f"invalid uCsim probe symbol: {name!r}")
    marker = prefix + ":" if prefix else ""
    entry = re.compile(rf"^{marker}[ \t]+([0-9A-Fa-f]+)[ \t]+_{name}(?:\s|$)")
    address = None
    area = None
    for line in link_map.splitlines():
        header = AREA.match(line)
        if header:
            area = header[1]
        found = entry.match(line)
        if found and (not areas or area in areas):
            if address is not None:
                raise ValueError(f"duplicate uCsim probe symbol: {name}")
            address = int(found[1], 16)
    if address is None:
        raise ValueError(f"missing uCsim symbol in the requested memory space: {name}")
    return address


def octet(value):
    return type(value) is int and 0 <= value <= 255


def replay_cases(config, stage):
    files = config.get("files", {})
    if "vectors" not in files:
        value = config.get("pass_value")
        if not octet(value) or value == 0:
            raise ValueError("uCsim pass_value must be a nonzero octet")
        return [{"id": "completion", "expect": [{"symbol": config.get("status"), "space": "xdata", "value": value}]}]
    from xplat_engine.model.manifest import read_document
    document = read_document(stage / files["vectors"])
    if not isinstance(document, dict) or set(document) != {"schema", "cases"} or type(document["schema"]) is not int or document["schema"] != 1:
        raise ValueError("invalid uCsim vector file")
    cases = document["cases"]
    if not isinstance(cases, list) or not cases:
        raise ValueError("uCsim needs at least one vector")
    ids = set()
    for case in cases:
        if (not isinstance(case, dict) or set(case) != {"id", "write", "expect"} or
                not isinstance(case["id"], str) or not case["id"] or case["id"] in ids):
            raise ValueError("invalid or duplicate uCsim vector")
        ids.add(case["id"])
    return cases


def fixture_buffers(plan, image, link_map, region):
    access = model_access(plan)
    result = {}
    # The linker supplies an XDATA address. The owner's assembler declaration supplies
    # the exact object extent, including the case where it is the final symbol in XSEG.
    for name, grant in access["write_buffers"].items():
        owner_sources = plan["packages"][grant["owner"]]["sources"]
        sizes = []
        pattern = rf"(?m)^_{re.escape(name)}::[ \t]*\n[ \t]+\.ds[ \t]+([0-9]+)[ \t]*$"
        for index, source in enumerate(plan["sources"]):
            if source in owner_sources:
                asm = image.parent / "objects-sdcc" / f"unit{index}.asm"
                sizes.extend(int(value) for value in re.findall(pattern, asm.read_text()))
        base = symbol(link_map, "D", name, SPACES["xdata"][2])
        if len(sizes) != 1 or not 0 < grant["bytes"] <= sizes[0]:
            raise ValueError(f"{name}: fixture grant exceeds or lacks the owner's compiled XDATA object")
        if base < region["origin"] or base + sizes[0] > region["origin"] + region["size"]:
            raise ValueError(f"{name}: fixture object exceeds the selected XDATA region")
        if any(first < base + sizes[0] and base < last for first, last in result.values()):
            raise ValueError(f"{name}: overlapping fixture input objects")
        result[name] = (base, base + grant["bytes"])
    return result


def case_commands(case, config, link_map, buffers):
    stop = symbol(link_map, "C", config.get("stop"))
    commands = []
    stops = []
    if "write" in case:
        transfer = case["write"]
        if not isinstance(transfer, dict) or set(transfer) != {"symbol", "bytes"}:
            raise ValueError("invalid uCsim XDATA transfer")
        data = transfer["bytes"]
        if not isinstance(data, list) or not data or not all(octet(item) for item in data):
            raise ValueError("uCsim vectors must contain octets")
        name = transfer["symbol"]
        if not isinstance(name, str) or name not in buffers:
            raise ValueError(f"uCsim vector needs a firmware-granted XDATA fixture buffer: {name!r}")
        base, end = buffers[name]
        if len(data) > end - base:
            raise ValueError(f"uCsim vector exceeds the {end - base}-byte fixture grant for {name}")
        ready = symbol(link_map, "C", config.get("ready"))
        stops.append(ready)
        digits = " ".join(f"0x{i:02x}" for i in data)
        commands += [f"run 0 0x{ready:x}", f"set memory xram 0x{base:x} {digits}"]
    commands.append(f"run 0x{(stops[-1] if stops else 0):x} 0x{stop:x}")
    stops.append(stop)
    expected = {}
    readings = case["expect"]
    if not isinstance(readings, list) or not readings:
        raise ValueError("uCsim vector needs at least one observation")
    for reading in readings:
        if not isinstance(reading, dict) or set(reading) != {"symbol", "space", "value"}:
            raise ValueError("invalid uCsim observation")
        space, name, value = reading["space"], reading["symbol"], reading["value"]
        if not isinstance(space, str) or space not in SPACES or not octet(value):
            raise ValueError("invalid uCsim observation space or octet")
        prefix, memory, areas = SPACES[space]
        address = symbol(link_map, prefix, name, areas)
        if space == "xdata" and any(first <= address < end for first, end in buffers.values()):
            raise ValueError(f"{name}: observations cannot alias a fixture input")
        if name in expected:
            raise ValueError(f"duplicate uCsim observation: {name}")
        expected[name] = value
        commands.append(f"expression /x {memory}[0x{address:x}]")
    commands.append("quit")
    return commands, stops, expected


def run_case(case, config, prepared, runner, image, env):
    commands, stops, expected = prepared
    try:
        run = run_observer([runner, "-q", "-b", "-t", config["cpu"], "-c", "-", "app.ihx"],
                             input="\n".join(commands) + "\n", text=True, cwd=image, env=env,
                             capture_output=True, timeout=10)
    except subprocess.TimeoutExpired as error:
        raise ValueError(f"8051 vector {case['id']} did not reach the probe before timeout") from error
    actual_stops = [int(value, 16) for value in re.findall(r"(?m)^Stop at 0x([\da-fA-F]+):[^\n]*Breakpoint", run.stdout)]
    values = [int(value, 16) for value in re.findall(r"(?m)^([a-fA-F0-9]{1,2})[ \t]*$", run.stdout)]
    if run.returncode or actual_stops != stops or len(values) != len(expected):
        raise ValueError(f"uCsim failed to observe completion for vector {case['id']} (exit {run.returncode})")
    actual = dict(zip(expected, values))
    for name, value in actual.items():
        if value != expected[name]:
            raise ValueError(f"8051 {case['id']}: {name} was 0x{value:02x}, expected 0x{expected[name]:02x}")
    print(f"uCsim {config['cpu']} {case['id']}: " + " ".join(f"{n}=0x{v:02x}" for n, v in actual.items()))
    return {"id": case["id"], "observations": actual}


def tool_identity(plan, env):
    return program_identity(env, "ucsim_51", "s51")


def execute(plan, image, platform_root, env):
    config = plan["test"]
    if config.get("cpu") not in ("C52", "52", "C51", "51"):
        raise ValueError("unsupported uCsim CPU model")
    runner = model_program(env, "ucsim_51", "s51")
    if not runner:
        raise ValueError("missing 8051 instruction executor: install ucsim_51 or s51")
    runner = Path(runner).resolve()
    link_map = (image / "link.map").read_text()
    region = plan["hardware"]["memory"][plan["build"]["config"]["memory"]["xram"]]
    upper_iram = plan["hardware"]["core"]["capabilities"].get("indirect_upper_iram")
    if upper_iram is True and config["cpu"] not in ("C52", "52"):
        raise ValueError("the linked 8052 core requires the C52 uCsim CPU model")
    buffers = fixture_buffers(plan, image, link_map, region)
    cases = replay_cases(config, image.parent)
    prepared = [case_commands(case, config, link_map, buffers) for case in cases]
    cases = [run_case(case, config, script, runner, image, env) for case, script in zip(cases, prepared)]
    version = observer_output([runner, "-v"], text=True, env=env, stderr=subprocess.STDOUT,
                                      timeout=15).strip()
    return {"passed": True, "level": "model", "executor": "ucsim", "version": version.rsplit(": ", 1)[-1],
            "executable_sha256": hashlib.sha256(runner.read_bytes()).hexdigest(), "cpu": config["cpu"], "cases": cases}
