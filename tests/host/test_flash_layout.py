"""Partition and flasher negatives are separate from any physical write operation."""
from copy import deepcopy
import hashlib
import struct
import unittest

from xplat_engine.model.flash import validate_layout


def table(parts):
    raw = b"".join(struct.pack("<2sBBII16sI", b"\xaaP", kind, sub, start, size, name.encode(), 0)
                   for name, kind, sub, start, size in parts)
    return raw + b"\xeb\xeb" + b"\xff" * 14 + hashlib.md5(raw, usedforsecurity=False).digest()


class FlashLayout(unittest.TestCase):
    def setUp(self):
        self.parts = [("otadata", 1, 0, 0x9000, 8192), ("ota_0", 0, 16, 0x10000, 65536),
                      ("ota_1", 0, 17, 0x20000, 65536)]
        self.settings = {"flash_size": "4MB"}
        self.conf = {"PARTITION_TABLE_OFFSET": 32768, "BOOTLOADER_OFFSET_IN_FLASH": 0,
                     "ESPTOOLPY_FLASHSIZE": "4MB", "BOOTLOADER_APP_ROLLBACK_ENABLE": True}
        self.rows = [{"role": role, "offset": off, "bytes": size} for role, off, size in (
            ("bootloader", 0, 18122), ("partition-table", 32768, 128),
            ("otadata", 0x9000, 8192), ("app", 65536, 64000))]

    def validate(self, rows=None, raw=None):
        return validate_layout(rows or self.rows, raw or table(self.parts), self.settings, self.conf)

    def test_valid_and_mutated_table(self):
        self.assertEqual([p["name"] for p in self.validate()], ["otadata", "ota_0", "ota_1"])
        with self.assertRaisesRegex(ValueError, "MD5"):
            self.validate(raw=table(self.parts)[:-1] + b"x")
        self.parts[-1] = ("ota_1", 0, 17, 65536, 65536)
        with self.assertRaisesRegex(ValueError, "overlap"):
            self.validate()

    def test_flash_offsets_capacity_and_role(self):
        for field, value in (("offset", 0x8001), ("offset", 4194304), ("offset", 0x9000),
                             ("offset", 0x30000), ("bytes", 65537), ("role", "bootloader")):
            with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                rows = deepcopy(self.rows)
                rows[-1][field] = value
                self.validate(rows)
        with self.assertRaisesRegex(ValueError, "missing initial"):
            self.validate([r for r in self.rows if r["role"] != "otadata"])
        self.settings["flash_size"] = "2MB"
        with self.assertRaisesRegex(ValueError, "capacity"):
            self.validate()

    def test_rollback_requires_second_slot(self):
        self.parts.pop()
        self.rows[1]["bytes"] -= 32
        with self.assertRaisesRegex(ValueError, "two sufficiently"):
            self.validate()
