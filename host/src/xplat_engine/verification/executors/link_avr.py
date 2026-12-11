"""Inject the frozen vectors through the ATmega328P USART0 on simavr."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from xplat_engine.infrastructure.files import file_hash
from xplat_engine.verification.process import model_program, program_identity
from xplat_engine.verification.fixture import model_access
from xplat_engine.verification.executors.probes import probe_file


def simavr_installation(env):
    prefix = Path(env.get("XPLAT_SIMAVR_PREFIX", os.environ.get("XPLAT_SIMAVR_PREFIX", "/usr"))).resolve()
    includes = prefix / "include/simavr"
    compiler = model_program(env, "cc")
    if not compiler or not (includes / "sim_avr.h").is_file():
        return None
    multiarch = subprocess.check_output([compiler, "-print-multiarch"], env=env, text=True, timeout=10).strip()
    libdir = prefix / "lib" / multiarch
    if not (libdir / "libsimavr.so").is_file():
        libdir = prefix / "lib"
    return (compiler, includes, libdir) if (libdir / "libsimavr.so").is_file() else None


def tool_identity(plan, env):
    installation = simavr_installation(env)
    if installation is None:
        return {"available": False}
    _, includes, libdir = installation
    return {"cc": program_identity(env, "cc"), "libsimavr_sha256": file_hash(libdir / "libsimavr.so"),
            "headers": {p.relative_to(includes).as_posix(): file_hash(p)
                        for p in sorted(includes.rglob("*.h")) if p.is_file()}}


def compile_probe(source, output, env):
    """Build a host observation program against the selected simavr installation."""
    installation = simavr_installation(env)
    if installation is None:
        raise ValueError("simavr development files and host CC required; set XPLAT_SIMAVR_PREFIX if needed")
    compiler, includes, libdir = installation
    subprocess.run([compiler, "-std=c99", "-O2", "-I" + str(includes), source, "-L" + str(libdir),
                    "-Wl,-rpath," + str(libdir), "-lsimavr", "-o", output], check=True, env=env, timeout=30)


def execute(plan, image, platform_root, env):
    model_access(plan, ("atmega328p-16mhz-ref", "contract-v1"), peer=("uart.USART0",), observe=("gpio.PB5",),
                 clocks=(("cpu", 16000000),))
    vectors = probe_file(plan, image, "vectors", "tests/vectors/link-v1.json")
    replay_source = probe_file(plan, image, "uart-probe", "platform/providers/runtime/avr/tests/uart_sim.c")
    timeout_source = probe_file(plan, image, "activity-probe", "platform/providers/runtime/avr/tests/avr_activity.c")
    replay_script = probe_file(plan, image, "replay", "platform/providers/runtime/avr/tests/check_uart.py")
    elf = image / "app.elf"
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        for name, source in (("replay", replay_source), ("activity", timeout_source)):
            compile_probe(source, work / name, env)
        vectors_run = subprocess.check_output([sys.executable, replay_script, "--sim", work / "replay",
                                               "--elf", elf, "--vectors", vectors], text=True, env=env, timeout=45)
        timeout_run = subprocess.check_output([work / "activity", elf], text=True, env=env, timeout=30)
    print(vectors_run + timeout_run, end="")
    return {"passed": True, "level": "model", "model": "simavr-atmega328p",
            "vector_results": vectors_run.splitlines(), "activity_result": timeout_run.splitlines()[-1]}
