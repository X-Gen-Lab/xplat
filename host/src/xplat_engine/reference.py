"""Target identities supported by detached schema 1 reference builds."""
from pathlib import Path


TARGETS = {
    "host": ("linux-x86-64", "posix", "sdk", "x86_64", ("host-demo", "host.map")),
    "avr": ("atmega328p-16mhz-ref", "bare", "platform/ports/avr", "avr", ("link-echo.elf", "link-echo.hex", "link-echo.map")),
    "g474-bare": ("nucleo-g474re", "bare", "platform/ports/g474", "arm-none-eabi", ("app.elf", "app.bin", "link.map")),
    "g474-freertos": ("nucleo-g474re", "freertos", "platform/ports/g474", "arm-none-eabi", ("app.elf", "app.bin", "link.map")),
}
KERNEL_PACKAGE = "platform/dependencies/cache/FreeRTOS-Kernel-V11.1.0.tar.gz"
KERNEL_DIGEST = "31e570365bc3feb7fbbfa36b93cbc4e2da22f4d02801a1b1513b0f25594f1cea"
RUNTIME_OUTPUTS = {
    "host": ("linux-event-loop", "linux-event-loop.map"),
    "avr": ("avr.elf", "avr.hex", "avr.map"),
    "g474-freertos": ("g474.elf", "g474.bin", "g474.map"),
}
REVISION = "contract-v1"


def add_replay_commands(commands):
    restore = commands.add_parser("restore", help="build from a detached target.lock")
    restore.add_argument("--lock", type=Path, required=True)
    restore.add_argument("--out-dir", type=Path)
    restore.add_argument("--target", choices=tuple(TARGETS), help="require this build target")
    flash = commands.add_parser("flash", help="plan or execute a registered target flash")
    flash.add_argument("--target", required=True, choices=("avr", "g474-bare", "g474-freertos"))
    flash.add_argument("--runtime", action="store_true", help="require a streaming runtime application")
    flash.add_argument("--board", required=True)
    flash.add_argument("--revision", required=True)
    flash.add_argument("--from-dir", type=Path, required=True, help="output directory containing current/")
    flash.add_argument("--programmer", required=True)
    flash.add_argument("--device", required=True, help="explicit programmer selector")
    flash.add_argument("--execute", action="store_true", help="run the verified flash plan on the selected programmer")
    cross = commands.add_parser("cross-build", help="build an MCU reference image")
    cross.add_argument("target", choices=["avr", "g474-bare", "g474-freertos"])
    cross.add_argument("--out-dir", type=Path)
