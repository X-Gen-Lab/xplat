"""Independent fixtures for the ESP-IDF application image reconciliation tool."""
from hashlib import sha256
from struct import pack, pack_into
import unittest

from engineering.quality.verify_idf_payload import audit


def image(chunks):
    # Unsigned ESP32-P4 application. Recompute the checksum and appended digest
    # even for corrupt content, so tests reach the independent ELF comparison.
    binary = bytearray(pack("<BBBBI", 0xe9, len(chunks), 0, 0, 0x4ff00000) + bytes(15) + b"\x01")
    binary[12] = 18
    checksum = 0xef
    for addr, data in chunks:
        binary.extend(pack("<II", addr, len(data)) + data)
        for value in data:
            checksum ^= value
    binary.extend(bytes(15 - len(binary) % 16))
    binary.append(checksum)
    return bytes(binary) + sha256(binary).digest()


def fixture():
    text, data = b"A" * 18, b"DATA"
    code = b"abcdefghijklmnop"
    descriptor = b"\x32\x54\xcd\xab" + bytes(252)
    contents = [(".spm.text", 0x30100000, True, text), (".spm.data", 0x30100014, False, data),
                (".iram0.text", 0x4ff00000, True, code), (".flash.appdesc", 0x40060020, False, descriptor)]
    elf = bytearray(52)
    elf[:7] = b"\x7fELF\x01\x01\x01"
    pack_into("<HHII", elf, 16, 2, 243, 1, 0x4ff00000)
    records = [bytes(40)]
    names = bytearray(b"\x00")
    reports = []
    for name, address, executable, blob in contents:
        records.append(pack("<10I", len(names), 1, 6 if executable else 2, address, len(elf), len(blob), 0, 0, 1, 0))
        names.extend(name.encode() + b"\x00")
        elf.extend(blob)
        reports.append(dict(name=name, size=len(blob), vma=address, lma=address, file_payload_bytes=len(blob),
                            flags=["ALLOC", "LOAD", "CODE" if executable else "DATA"]))
    records.append(pack("<10I", len(names), 8, 3, 0x4ff00010, len(elf), 8, 0, 0, 1, 0))
    names.extend(b".bss\x00")
    reports.append(dict(name=".bss", size=8, file_payload_bytes=0, flags=["ALLOC"]))
    records.append(pack("<10I", len(names), 3, 0, 0, len(elf), len(names) + 10, 0, 0, 1, 0))
    elf.extend(names + b".shstrtab\x00")
    pack_into("<I", elf, 32, len(elf))
    pack_into("<3H", elf, 46, 40, len(records), len(records) - 1)
    elf.extend(b"".join(records))

    def bank(name, used):
        return dict(name=name, used=used, total=8192, free=8192-used, parts={"area": {"size": used}})

    banks = {k: bank(k, size) for k, size in (("HP core RAM", 22), ("DIRAM", 24), ("LP RAM", 16))}
    chunks = [(0x40060020, descriptor[:144] + sha256(elf).digest() + descriptor[176:]),
              (0x4ff00008, code[8:]), (0x30100000, text + bytes(2) + data), (0x4ff00000, code[:8])]
    report = dict(sections=reports, banks=banks, internal_ram_bytes=46, retention_ram_bytes=16,
                  static_ram_bytes=62, ram_load_segments={name: len(blob) for name, _, _, blob in contents[:-1]},
                  ram_load_bytes=38, ram_code_copy_bytes=34, initialized_ram_copy_bytes=4,
                  application_bytes=len(image(chunks)))
    return report, bytes(elf), chunks


class PayloadTests(unittest.TestCase):
    def test_split_sections_and_alignment_do_not_count_bss_or_padding_as_ram_payload(self):
        report, elf, chunks = fixture()
        result = audit(report, elf, image(chunks))
        self.assertEqual(result["verified_sections"], 4)
        self.assertEqual(result["section_payload_bytes"], 294)
        self.assertEqual(result["ram_load_bytes"], 38)
        self.assertEqual(result["spm_payload_bytes"], 22)
        self.assertEqual(result["static_ram_bytes"], 62)
        self.assertEqual(result["elf_sha256"], sha256(elf).hexdigest())

    def test_resealed_wrong_bytes_and_mapping_fail(self):
        for index, pos, reason in [(0, 144, "appdesc"), (1, 1, "iram0.text"),
                                   (2, 18, "unexpected BIN data"), (2, 21, "spm.data")]:
            with self.subTest(index=index, pos=pos):
                report, elf, chunks = fixture()
                addr, blob = chunks[index]
                chunks[index] = addr, blob[:pos] + bytes([blob[pos] ^ 1]) + blob[pos + 1:]
                with self.assertRaisesRegex(ValueError, reason):
                    audit(report, elf, image(chunks))
        report, elf, chunks = fixture()
        chunks[1] = chunks[3]
        with self.assertRaisesRegex(ValueError, "overlapping"):
            audit(report, elf, image(chunks))

    def test_truncated_or_mismatched_images_fail(self):
        report, elf, chunks = fixture()
        app = image(chunks)
        for altered, firmware in [(elf[:8], app), (elf[:-1], app), (elf, app[:12]), (elf, app[:-1]),
                                  (elf, app[:-1] + bytes([app[-1] ^ 1])), (elf, bytes(4) + app[4:])]:
            with self.subTest(lengths=(len(altered), len(firmware))), self.assertRaises(ValueError):
                audit(report, altered, firmware)

    def test_omitting_the_spm_bank_fails_even_after_recalculating_totals(self):
        report, elf, chunks = fixture()
        del report["banks"]["HP core RAM"]
        report.update(static_ram_bytes=40, internal_ram_bytes=24)
        with self.assertRaisesRegex(ValueError, "HP core RAM"):
            audit(report, elf, image(chunks))

    def test_section_labels_and_lengths_must_match_the_elf(self):
        for change, reason in [({"vma": 0}, "metadata"), ({"file_payload_bytes": 4}, "metadata"),
                               ({"flags": ["ALLOC", "LOAD", "DATA"]}, "flags")]:
            with self.subTest(change=change):
                report, elf, chunks = fixture()
                report["sections"][0].update(change)
                with self.assertRaisesRegex(ValueError, reason):
                    audit(report, elf, image(chunks))
        report, elf, chunks = fixture()
        report["sections"].pop(1)
        with self.assertRaisesRegex(ValueError, "missing resource payload"):
            audit(report, elf, image(chunks))

    def test_partial_ram_prefix_or_inconsistent_banks_fail(self):
        report, elf, chunks = fixture()
        binary = image(chunks)
        for field, wrong in [("internal_ram_bytes", 24), ("retention_ram_bytes", None),
                             ("static_ram_bytes", 46), ("ram_load_segments", {".iram0.text": 16}),
                             ("ram_code_copy_bytes", 16), ("ram_load_bytes", 16)]:
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, field):
                audit({**report, field: wrong}, elf, binary)
        report["banks"]["LP RAM"]["parts"]["area"]["size"] -= 1
        with self.assertRaisesRegex(ValueError, "bank parts"):
            audit(report, elf, binary)
