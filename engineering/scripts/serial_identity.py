"""Read the USB identity of an already-open Linux serial TTY.

Use the same fd for identification and capture. The pinned identity belongs
to the USB interface (often an external USB-UART adapter). Board identity and
wiring are supplied by the fixture inventory.
"""
import os
from pathlib import Path
import re
import stat


PINS = {"vendor_id", "product_id", "serial", "interface"}


def _attribute(device, name):
    # sysfs terminates these attributes with one newline. Preserve serial case.
    value = (device / name).read_text(encoding="utf-8").removesuffix("\n")
    if not value or not value.isprintable() or value != value.strip():
        raise ValueError(f"missing or malformed USB {name}")
    return value


def _hex_attribute(device, name, width):
    value = _attribute(device, name)
    if re.fullmatch(r"[0-9a-fA-F]{%d}" % width, value) is None:
        raise ValueError(f"invalid USB {name}")
    return value.lower()


def _usb_type(node, usb_bus):
    if (node / "subsystem").resolve() != usb_bus:
        return None
    for line in (node / "uevent").read_text(encoding="ascii").splitlines():
        if line.startswith("DEVTYPE="):
            return line.removeprefix("DEVTYPE=")
    raise ValueError("USB sysfs entry has no DEVTYPE")


def detect_usb(fd: int, *, sys_root=Path("/sys")) -> dict:
    """Identify the tty, nearest USB interface and its own physical USB device.

    Returns lowercase four-digit vendor/product IDs, a two-digit interface
    number, the exact USB serial string and the kernel tty basename. Raises
    ValueError for non-USB TTYs, PTYs, inaccessible or incomplete identities.
    sys_root is a trusted kernel sysfs mount; tests inject a private tree.
    """
    try:
        info = os.fstat(fd)
        if not stat.S_ISCHR(info.st_mode) or not os.isatty(fd):
            raise ValueError("capture requires a character-device TTY")
        sysfs = Path(sys_root).resolve(strict=True)
        number = f"{os.major(info.st_rdev)}:{os.minor(info.st_rdev)}"
        tty = (sysfs / "dev/char" / number).resolve(strict=True)
        devices = sysfs / "devices"
        tty_class = sysfs / "class/tty"
        if (not tty.is_relative_to(devices) or tty.is_relative_to(devices / "virtual")
                or (tty_class / tty.name).resolve(strict=True) != tty
                or (tty / "subsystem").resolve(strict=True) != tty_class
                or _attribute(tty, "dev") != number):
            raise ValueError("fd does not resolve to a physical kernel tty")
        usb_bus = sysfs / "bus/usb"
        for interface in tty.parents:
            if interface == devices:
                break
            kind = _usb_type(interface, usb_bus)
            if kind is None:
                continue
            # Stop at the first USB object. A hub's serial cannot stand in for
            # a missing device serial or interface descriptor.
            device = interface.parent
            if kind != "usb_interface" or _usb_type(device, usb_bus) != "usb_device":
                break
            return {"vendor_id": _hex_attribute(device, "idVendor", 4),
                    "product_id": _hex_attribute(device, "idProduct", 4),
                    "serial": _attribute(device, "serial"),
                    "interface": _hex_attribute(interface, "bInterfaceNumber", 2),
                    "tty": tty.name}
    except (OSError, UnicodeError, RuntimeError) as error:
        raise ValueError(f"cannot read USB identity of serial fd: {error}") from error
    raise ValueError("tty has no directly identifiable USB interface and device")


def verify_usb(observed: dict, expected: dict) -> None:
    """Check all four pinned USB fields, and optionally the kernel tty name.

    expected uses the canonical strings returned by detect_usb. A missing,
    extra or different field raises ValueError before any serial exchange.
    """
    if not isinstance(observed, dict) or set(observed) != PINS | {"tty"}:
        raise ValueError("incomplete observed USB identity")
    if not isinstance(expected, dict) or set(expected) not in (PINS, PINS | {"tty"}):
        raise ValueError("expected USB identity requires vendor_id, product_id, serial and interface")
    for field in sorted(expected):
        if expected[field] != observed[field]:
            raise ValueError(f"USB {field} mismatch: expected {expected[field]!r}, observed {observed[field]!r}")


if __name__ == "__main__":
    import argparse
    import json
    import sys

    parser = argparse.ArgumentParser(description="Inspect an open USB tty identity without sending bytes")
    parser.add_argument("device", type=Path)
    args = parser.parse_args()
    try:
        fd = os.open(args.device, os.O_RDONLY | os.O_NOCTTY | os.O_NONBLOCK)
        try:
            print(json.dumps(detect_usb(fd), indent=2))
        finally:
            os.close(fd)
    except (OSError, ValueError) as error:
        sys.exit(str(error))
