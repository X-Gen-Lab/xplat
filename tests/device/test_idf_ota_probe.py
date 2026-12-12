"""Fail closed on inconsistent OTA observations independently of QEMU."""
import binascii
import contextlib
import hashlib
import io
import json
from pathlib import Path
import runpy
import struct
import tempfile
import unittest

CHECK = runpy.run_path(str(Path(__file__).resolve().parents[2] / "examples/native/esp32s3-ota/check.py"))


class IDFOtaProbe(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.work = Path(folder.name)

    def test_only_standalone_uart_records(self):
        log = self.work / "uart.log"
        log.write_bytes(b"ROM\r\nXP021 first\r\ndiagnostic XP021 unexpected\r\n")
        with self.assertRaisesRegex(ValueError, "standalone"):
            CHECK["markers"](log)
        log.write_bytes(b"ROM\r\nXP021 first\r\nXP021 second\r\n")
        self.assertEqual(CHECK["markers"](log), ["first", "second"])

    def test_flash_roles_encryption_and_duplicate_offsets(self):
        plan = self.work / "flasher_args.json"
        plan.write_text('{"flash_files": {"0x0": "first", "0x0": "second"}}')
        with self.assertRaisesRegex(ValueError, "duplicate"):
            CHECK["read_json"](plan)
        data = {"flash_files": {}, "extra_esptool_args": {"chip": "esp32s3"},
                "flash_settings": {"flash_mode": "dio", "flash_size": "keep", "flash_freq": "80m"},
                "write_flash_args": ["--flash_mode", "dio", "--flash_size", "keep", "--flash_freq", "80m"]}
        for name, offset in [("bootloader", 0), ("partition-table", 0x8000), ("otadata", 0xe000), ("app", 0x10000)]:
            file = CHECK["FACTORY_FILES"][offset]
            data["flash_files"][hex(offset)] = file
            data[name] = {"file": file, "offset": hex(offset), "encrypted": "false"}
        self.assertEqual(CHECK["factory_files"](data), CHECK["FACTORY_FILES"])
        for key, field, value in [("flash_files", "0", "bootloader/bootloader.bin"),
                                  ("app", "offset", "0x100000"), ("otadata", "encrypted", "true"),
                                  ("partition-table", "file", "other.bin"), ("flash_settings", "flash_freq", "40m")]:
            with self.subTest(key=key, field=field):
                copy = json.loads(json.dumps(data))
                copy[key][field] = value
                with self.assertRaises(ValueError):
                    CHECK["factory_files"](copy)

    def test_persistent_store_exact_images_crc_and_unused_bytes(self):
        raw = bytearray(b"\xff" * CHECK["FLASH"])
        for stage, slot in [("ready", "ota_1"), ("reject", "ota_0")]:
            offset = CHECK["SLOTS"][slot]
            image = stage.encode("ascii")
            raw[offset:offset+len(image)] = image
            (self.work / f"{stage}.bin").write_bytes(image)
        for offset, seq, state in [(0xe000, 3, 3), (0xf000, 2, 2)]:
            crc = binascii.crc32(struct.pack("<I", seq), 0xffffffff)
            struct.pack_into("<I20xII", raw, offset, seq, state, crc)
        verify = CHECK["verify_store"]
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(verify(self.work, raw, 3), hashlib.sha256(raw).hexdigest())
            for address in [0xe01c, 0xf018, 0x10000, 0x100000, 0x110000, 0x1fffff]:
                with self.subTest(address=address):
                    changed = raw.copy()
                    changed[address] ^= 1
                    with self.assertRaises(ValueError):
                        verify(self.work, changed, 3)
            with self.assertRaises(ValueError):
                verify(self.work, raw[:-1], 3)
