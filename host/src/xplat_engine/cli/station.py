"""Inspect a device operation. Explicit execution is bound to the exact reviewed plan."""
import argparse
from pathlib import Path

from xplat_engine.build.station import operate
from xplat_engine.infrastructure.files import encoded


def main(command, argv):
    parser = argparse.ArgumentParser(prog="xplat " + command, description=__doc__)
    parser.add_argument("--out-dir", type=Path, required=True, help="verified build output")
    parser.add_argument("--target", required=True)
    parser.add_argument("--timeout", type=int, default=300, help="hard time limit in seconds")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true", help="only print the operation plan (default)")
    mode.add_argument("--execute", metavar="PLAN_SHA256", help="authorize this exact operation on the selected device")
    if command != "monitor":
        parser.add_argument("--probe", choices=("openocd", "jlink", "cubeprogrammer", "renode"),
                            help="STM32 probe adapter, plan only")
        parser.add_argument("--role", help="expected STM32 image role (default app)")
        parser.add_argument("--export-dir", type=Path, help="new directory for STM32 payloads and debug scripts")
    if command == "debug":
        parser.add_argument("--interface", choices=("builtin", "ftdi", "bridge"))
        parser.add_argument("--device", required=True, help="adapter serial or Renode board ID")
    else:
        parser.add_argument("--port", required=command == "monitor", help="explicit Linux serial port")
        parser.add_argument("--device", required=True, help="probe serial, ESP base MAC or USB serial for monitor")
        if command == "monitor":
            parser.add_argument("--baud", type=int, default=115200)
    args = parser.parse_args(argv)
    args.command = command
    if getattr(args, "probe", None):
        if args.execute is not None or getattr(args, "port", None) or getattr(args, "interface", None):
            parser.error("STM32 probe plans do not accept --execute, --port or --interface")
        from xplat_engine.build.stm32_probe import plan
        result = plan(args)
    else:
        if command == "flash" and not args.port:
            parser.error("ESP-IDF flash requires --port")
        if command == "debug" and not args.interface:
            args.interface = "builtin"
        if getattr(args, "export_dir", None) or getattr(args, "role", None) is not None:
            parser.error("--role and --export-dir require --probe")
        result = operate(args)
    print(encoded(result).decode(), end="")
    return 0
