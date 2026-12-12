"""Exercise serial identity through fd inspection and synthetic Linux sysfs."""
import os
from pathlib import Path
import stat
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from engineering.scripts.serial_identity import detect_usb, verify_usb


class SerialIdentityTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.tty_class = self.root / "class/tty"
        self.usb_bus = self.root / "bus/usb"
        for parent in (self.tty_class, self.usb_bus, self.root / "dev/char"):
            parent.mkdir(parents=True)
        self.device = self.root / "devices/pci0000:00/usb2/2-3"
        self.interface = self.device / "2-3:1.2"
        self.tty = self.interface / "tty/ttyACM0"
        self.tty.mkdir(parents=True)
        (self.tty / "subsystem").symlink_to(self.tty_class)
        (self.tty / "dev").write_text("166:0\n")
        (self.tty_class / self.tty.name).symlink_to(self.tty)
        (self.root / "dev/char/166:0").symlink_to(self.tty)
        for node, kind in ((self.device, "usb_device"), (self.interface, "usb_interface")):
            (node / "subsystem").symlink_to(self.usb_bus)
            (node / "uevent").write_text("DEVTYPE=" + kind + "\n")
        for field, value in {"idVendor": "0483", "idProduct": "374B", "serial": "Probe-A"}.items():
            (self.device / field).write_text(value + "\n")
        (self.interface / "bInterfaceNumber").write_text("02\n")
        self.expected = {"vendor_id": "0483", "product_id": "374b", "serial": "Probe-A",
                         "interface": "02", "tty": "ttyACM0"}

    def inspect(self):
        # Only kernel fd metadata is stubbed. Resolve and all lineage reads use real files.
        info = SimpleNamespace(st_mode=stat.S_IFCHR, st_rdev=os.makedev(166, 0))
        with patch("engineering.scripts.serial_identity.os.fstat", return_value=info), \
                patch("engineering.scripts.serial_identity.os.isatty", return_value=True):
            return detect_usb(12, sys_root=self.root)

    def test_climb_tty_class_interface_and_usb_device(self):
        observed = self.inspect()
        self.assertEqual(observed, self.expected)
        verify_usb(observed, self.expected)
        # Device node names may change across re-enumeration.
        verify_usb(observed, {k: v for k, v in self.expected.items() if k != "tty"})

    def test_wrong_identity_fields_and_underspecified_pin(self):
        for key, value in (("vendor_id", "0484"), ("product_id", "374c"), ("serial", "probe-a"),
                           ("interface", "01"), ("tty", "ttyACM1"), ("extra", "unrecognized")):
            with self.subTest(key=key), self.assertRaises(ValueError):
                verify_usb(self.expected, {**self.expected, key: value})
        for key in ("vendor_id", "product_id", "serial", "interface"):
            with self.subTest(missing=key), self.assertRaises(ValueError):
                verify_usb(self.expected, {k: v for k, v in self.expected.items() if k != key})

    def test_missing_serial_does_not_borrow_parent_hub_serial(self):
        (self.device / "serial").unlink()
        (self.device.parent / "serial").write_text("Probe-A\n")
        with self.assertRaises(ValueError):
            self.inspect()

    def test_missing_or_wrong_usb_interface_is_rejected(self):
        (self.interface / "uevent").write_text("DEVTYPE=usb_device\n")
        with self.assertRaises(ValueError):
            self.inspect()

    def test_rejects_stale_tty_mapping_and_malformed_interface(self):
        (self.tty / "dev").write_text("166:1\n")
        with self.assertRaises(ValueError):
            self.inspect()
        (self.tty / "dev").write_text("166:0\n")
        (self.interface / "bInterfaceNumber").write_text("1x\n")
        with self.assertRaises(ValueError):
            self.inspect()

    def test_rejects_real_pty_and_regular_file(self):
        master, slave = os.openpty()
        try:
            for fd in (master, slave):
                with self.subTest(fd=fd), self.assertRaises(ValueError):
                    detect_usb(fd)
        finally:
            os.close(master)
            os.close(slave)
        with tempfile.TemporaryFile() as ordinary:
            with self.assertRaises(ValueError):
                detect_usb(ordinary.fileno())
