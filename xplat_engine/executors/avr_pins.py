"""Read an ATmega328P port's direction register and output latch after board initialization."""
from pathlib import Path
import re
import subprocess
import tempfile

from xplat_engine.executors.link_avr import compile_probe
from xplat_engine.link_probes import probe_file


def execute(plan, image, platform_root, env):
    spec = plan["test"]
    port = spec.get("port")
    if set(spec) != {"executor", "port", "ddr", "value", "files"} or set(spec["files"]) != {"probe"}:
        raise ValueError("avr-pins expects one locked observer")
    if port not in ("B", "C", "D") or any(type(spec.get(k)) is not int or not 0 <= spec[k] <= 255
                                          for k in ("ddr", "value")):
        raise ValueError("avr-pins expects ATmega328P port B/C/D and octet ddr/value")
    source = probe_file(plan, image, "probe", "examples/hardware/pin-output/probe.c")
    with tempfile.TemporaryDirectory(prefix="xplat-port-") as tmp:
        probe = Path(tmp) / "probe"
        compile_probe(source, probe, env)
        output = subprocess.check_output([probe, image / "app.elf", port], env=env, text=True, timeout=10)
    readings = re.findall(rf"^DDR{port}=([0-9a-f]{{2}}) PORT{port}=([0-9a-f]{{2}}) cycles=([0-9]+)$", output, re.M)
    if len(readings) != 1:
        raise ValueError(f"simavr returned no unique port {port} observation")
    direction, latch, cycles = readings[0]
    ddr, value = int(direction, 16), int(latch, 16)
    if (ddr, value) != (spec["ddr"], spec["value"]):
        raise ValueError(f"observed DDR{port}={ddr:#04x}, PORT{port}={value:#04x}, "
                         f"expected {spec['ddr']:#04x}, {spec['value']:#04x}")
    return {"passed": True, "level": "model", "model": "simavr-atmega328p", "cycles": int(cycles),
            "observed": {"port": port, "ddr": ddr, "value": value}}
