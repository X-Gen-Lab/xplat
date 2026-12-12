"""Run the actual Cortex-M FreeRTOS ports in CPU models, not STM32 hardware."""
from pathlib import Path
import subprocess
import tempfile

from xplat_engine.model.archive_inputs import resolve_archives, stage_archives
from xplat_engine.model.freertos import cortex_kernel, kernel_config
from xplat_engine.model.manifest import Inputs

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
RUNTIME = ROOT / "platform/providers/runtime"
PERIODIC = RUNTIME / "cortex-rtos"
MACHINES = [
    ("microbit", "cortex-m0plus", None, 16000000),
    ("mps2-an385", "cortex-m3", None, 25000000),
    ("mps2-an386", "cortex-m4", "fpv4-sp-d16", 25000000),
    ("mps2-an500", "cortex-m7", "fpv5-d16", 25000000),
    ("mps2-an505", "cortex-m33", "fpv5-sp-d16", 20000000),
]


def probe(work, machine, cpu, fpu, clock):
    flags = ["-mcpu=" + cpu, "-mthumb"]
    if fpu:
        flags.extend(["-mfpu=" + fpu, "-mfloat-abi=hard"])
    archive = cortex_kernel(cpu, flags, revision="r1p0" if cpu == "cortex-m7" else None)
    inputs = Inputs(ROOT, ROOT)
    (work / "FreeRTOSConfig.h").write_text(kernel_config(cpu, 2 if cpu == "cortex-m0plus" else 4))
    plan = resolve_archives([archive], "platform", ROOT, inputs)
    for key, path in inputs.paths.items():
        dest = work / key
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(path.read_bytes())
    stage_archives(plan, work)
    include = sorted({str(Path(h).parent) for h in plan["headers"]})
    rom, ram = (0x10000000, 0x30000000) if cpu == "cortex-m33" else (0, 0x20000000)
    if cpu == "cortex-m33":
        # AN505 enters the secure alias. This tests the secure-only frame,
        # not a TrustZone hand-off or the U5 non-secure boot configuration.
        flags.append("-DconfigRUN_FREERTOS_SECURE_ONLY=1")
    subprocess.run([
        "arm-none-eabi-gcc", *flags, "-std=c99", "-Os", "-Wall", "-Wextra", "-Werror",
        "-ffreestanding", "-fdata-sections", "-ffunction-sections", "-nostdlib", f"-DCLOCK_HZ={clock}",
        "-I.", "-I" + str(PERIODIC / "include"), "-I" + str(ROOT / "platform/contracts/execution/periodic"),
        "-I" + str(HERE), *["-I" + path for path in include],
        *plan["sources"], PERIODIC / "src/periodic.c", PERIODIC / "src/tick.c",
        RUNTIME / "freestanding/src/memory.c", HERE / "worker.c", "-lgcc",
        f"-Wl,--gc-sections,--defsym=rom_base={rom},--defsym=ram_base={ram}",
        "-T", HERE / "kernel.ld", "-o", "kernel.elf"
    ], cwd=work, check=True)
    model = subprocess.run([
        "qemu-system-arm", "-machine", machine, "-nographic", "-monitor", "none", "-serial", "none",
        "-icount", "shift=0,align=off,sleep=off", "-semihosting-config", "enable=on,target=native",
        "-kernel", "kernel.elf"
    ], cwd=work, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=15)
    if model.returncode or model.stdout.splitlines().count("SCHEDULED") != 1:
        raise RuntimeError(f"{machine}: exit {model.returncode} {model.stdout}")
    print(machine, cpu, "SCHEDULED", flush=True)


if __name__ == "__main__":
    for row in MACHINES:
        with tempfile.TemporaryDirectory() as tmp:
            probe(Path(tmp), *row)
