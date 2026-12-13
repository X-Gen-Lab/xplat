"""Read an ATmega328P port's direction register and output latch after board initialization."""
from pathlib import Path
import re
import tempfile

from xplat_engine.verification.process import observer_output
from xplat_engine.verification.executors.link_avr import compile_probe
from xplat_engine.verification.executors.link_avr import tool_identity as simavr_identity
from xplat_engine.verification.executors.probes import probe_file
from xplat_engine.verification.fixture import model_access


def tool_identity(plan, env):
    return simavr_identity(plan, env)


def execute(plan, image, platform_root, env):
    spec = plan["test"]
    port = spec.get("port")
    if set(spec) - {"fixture"} != {"executor", "port", "ddr", "value", "files"} or set(spec["files"]) != {"probe"}:
        raise ValueError("avr-pins expects one locked observer")
    if port not in ("B", "C", "D") or any(type(spec.get(k)) is not int or not 0 <= spec[k] <= 255
                                          for k in ("ddr", "value")):
        raise ValueError("avr-pins expects ATmega328P port B/C/D and octet ddr/value")
    permit = model_access(plan, ("atmega328p-16mhz-ref", "contract-v1"), clocks=(("cpu", 16000000),))
    pins = [key for key in (*permit["shared"], *permit["owns"]) if re.fullmatch(rf"gpio[.]P{port}[0-7]", key)]
    model_access(plan, observe=pins)
    mask = sum(1 << int(pin[-1]) for pin in pins)
    if not mask or (spec["ddr"] | spec["value"]) & ~mask:
        raise ValueError(f"port {port}: expected bits outside observed fixture pins")
    source = probe_file(plan, image, "probe", "examples/hardware/pin-output/probe.c")
    with tempfile.TemporaryDirectory(prefix="xplat-port-") as tmp:
        probe = Path(tmp) / "probe"
        compile_probe(source, probe, env)
        output = observer_output([probe, image / "app.elf", port], env=env, text=True, timeout=10)
    readings = re.findall(rf"^DDR{port}=([0-9a-f]{{2}}) PORT{port}=([0-9a-f]{{2}}) cycles=([0-9]+)$", output, re.M)
    if len(readings) != 1:
        raise ValueError(f"simavr returned no unique port {port} observation")
    direction, latch, cycles = readings[0]
    statuses = re.findall(r"^application_exit=(-?\d+)$", output, re.M)
    if len(statuses) != 1:
        raise ValueError("missing application exit at avr-libc termination")
    ddr, value = int(direction, 16) & mask, int(latch, 16) & mask
    if (ddr, value) != (spec["ddr"], spec["value"]):
        raise ValueError(f"observed DDR{port}={ddr:#04x}, PORT{port}={value:#04x}, "
                         f"expected {spec['ddr']:#04x}, {spec['value']:#04x}")
    return {"passed": True, "level": "model", "model": "simavr-atmega328p", "cycles": int(cycles),
            "exit_code": 0, "application": {"state": "returned", "exit_code": int(statuses[0]),
                                            "progress": [], "window_cycles": 10000},
            "observed": {"port": port, "ddr": ddr, "value": value}}
