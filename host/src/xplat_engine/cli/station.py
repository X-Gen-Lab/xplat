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
    parser.add_argument("--execute", metavar="PLAN_SHA256", help="authorize this exact operation on the selected device")
    if command == "debug":
        parser.add_argument("--interface", choices=("builtin", "ftdi", "bridge"), default="builtin")
        parser.add_argument("--device", required=True, help="JTAG adapter serial")
    else:
        parser.add_argument("--port", required=True, help="explicit Linux serial port")
        parser.add_argument("--device", required=True, help="base MAC for flash or USB serial number for monitor")
        if command == "monitor":
            parser.add_argument("--baud", type=int, default=115200)
    args = parser.parse_args(argv)
    args.command = command
    print(encoded(operate(args)).decode(), end="")
    return 0
