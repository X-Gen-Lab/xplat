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

    def test_vendor_app_role_chip_elf_and_payload(self):
        from xplat_engine.model.flash import validate_image
        header = bytearray(24)
        header[0], header[1], header[12], header[23] = 0xe9, 1, 5, 1
        data = bytearray(256)
        struct.pack_into("<I", data, 0, 0xabcd5432)
        data[144:176] = hashlib.sha256(b"ELF").digest()
        raw = header + struct.pack("<II", 0x3c000020, len(data)) + data + bytearray(16)
        raw[-1] = 0xef
        for byte in data:
            raw[-1] ^= byte
        raw.extend(hashlib.sha256(raw).digest())
        expected = data[144:176].hex()
        validate_image(raw, 5, spi_header=b"\0\0", app_elf_sha256=expected)
        for chip, elf in [(5, None), (5, "0" * 64), (9, expected)]:
            with self.assertRaises(ValueError):
                validate_image(raw, chip, spi_header=b"\0\0", app_elf_sha256=elf)
        for spi in (b"\x02\x2f", b"\0\x1f", b"\xff\xff"):
            with self.assertRaisesRegex(ValueError, "SPI"):
                validate_image(raw, 5, spi_header=spi, app_elf_sha256=expected)
        for offset in (0, 1, 23, 29, 32, 90, -35, -33, -5):
            changed = bytearray(raw)
            changed[offset] ^= 1
            with self.subTest(offset=offset), self.assertRaises(ValueError):
                validate_image(changed, 5, spi_header=b"\0\0", app_elf_sha256=expected)
        for truncated in [raw[:32], raw[:10], raw + b"extra"]:
            with self.assertRaises(ValueError):
                validate_image(truncated, 5, spi_header=b"\0\0", app_elf_sha256=expected)
