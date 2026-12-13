"""Validate the IDF boot layout and binary partition table against actual image intervals."""
import hashlib
import re
import struct

from xplat_engine.infrastructure.files import require
from xplat_engine.infrastructure.toolchain import elf_allocated_rows


SECTOR = 4096
ENTRY = struct.Struct("<2sBBII16sI")


def capacity(size):
    require(isinstance(size, str) and re.fullmatch(r"(1|2|4|8|16|32|64|128)MB", size),
            f"unknown ESP-IDF flash capacity: {size!r}")
    return int(size[:-2]) * 1024 * 1024


def partitions(raw, offset, limit, *, md5_required):
    require(offset % SECTOR == 0 and 0 < len(raw) <= SECTOR and len(raw) % ENTRY.size == 0,
            "invalid partition table offset or length")
    rows = []
    labels = set()
    verified = False
    for pos in range(0, len(raw), ENTRY.size):
        record = raw[pos:pos + ENTRY.size]
        if record == b"\xff" * ENTRY.size:
            require(raw[pos:] == b"\xff" * (len(raw) - pos), "partition entries after end marker")
            break
        magic, kind, subtype, start, size, label, flags = ENTRY.unpack(record)
        require(not verified, "partition after MD5 footer")
        if magic == b"\xeb\xeb":
            # ESP-IDF defines MD5 as its binary table checksum, independently of image SHA-256.
            require(record[2:16] == b"\xff" * 14 and
                    hashlib.md5(raw[:pos], usedforsecurity=False).digest() == record[16:],
                    "partition table MD5 mismatch")
            verified = True
            continue
        name = label.split(b"\0", 1)[0].decode("utf-8")
        require(magic == b"\xaaP" and name and name not in labels, "invalid or duplicate partition")
        require(start >= offset + SECTOR and size > 0 and start + size <= limit,
                f"partition outside flash: {name}")
        require(start % (65536 if kind == 0 else SECTOR) == 0, f"unaligned partition {name}")
        labels.add(name)
        rows.append(dict(name=name, type=kind, subtype=subtype, offset=start, bytes=size, flags=flags))
    require(verified or not md5_required, "missing partition table MD5")
    rows.sort(key=lambda part: part["offset"])
    for prev, item in zip(rows, rows[1:]):
        require(prev["offset"] + prev["bytes"] <= item["offset"],
                f"partition overlap: {prev['name']} and {item['name']}")
    require(any(p["type"] == 0 for p in rows), "no application partition")
    ota = [p for p in rows if p["type"] == 1 and p["subtype"] == 0]
    slots = [p["subtype"] for p in rows if p["type"] == 0 and 16 <= p["subtype"] < 32]
    if slots or ota:
        require(len(ota) == 1 and ota[0]["bytes"] == 2 * SECTOR and
                sorted(slots) == list(range(16, 16 + len(slots))) and slots, "inconsistent OTA layout")
    return rows


def validate_layout(entries, table, settings, raw_config):
    limit = capacity(settings.get("flash_size"))
    require(raw_config.get("ESPTOOLPY_FLASHSIZE") == settings["flash_size"],
            "flash plan and effective capacity disagree")
    by_role = {entry["role"]: entry for entry in entries}
    require(len(by_role) == len(entries) and {"bootloader", "partition-table", "app"} <= by_role.keys(),
            "incomplete or duplicate flash roles")
    table_offset = raw_config["PARTITION_TABLE_OFFSET"]
    require(by_role["bootloader"]["offset"] == raw_config["BOOTLOADER_OFFSET_IN_FLASH"] and
            by_role["partition-table"]["offset"] == table_offset, "boot or partition offset differs from SDK")
    rows = partitions(table, table_offset, limit, md5_required=raw_config.get("PARTITION_TABLE_MD5", True))
    end = 0
    for item in sorted(entries, key=lambda row: row["offset"]):
        off, size, role = item["offset"], item["bytes"], item["role"]
        require(type(off) is int and off >= end and off % SECTOR == 0 and type(size) is int and
                size > 0 and off + size <= limit, f"misaligned, overlapping or out of bounds image: {role}")
        end = off + size
        if role == "bootloader":
            require(end <= table_offset, "bootloader overlaps partition table")
        elif role == "partition-table":
            require(size == len(table), "partition table size changed")
        else:
            part = next((p for p in rows if p["offset"] == off), None)
            require(part and size <= part["bytes"], f"image exceeds or misses partition: {role}")
            if role == "app":
                require(part["type"] == 0 and part["subtype"] in (0, 16), "wrong application partition")
            elif role == "otadata":
                require((part["type"], part["subtype"]) == (1, 0) and size == part["bytes"],
                        "incorrect OTA metadata image")
            else:
                require(part["type"] == 1 and role == part["name"], f"unrecognized data image: {role}")
    if any(p["type"] == 1 and p["subtype"] == 0 for p in rows):
        require("otadata" in by_role, "missing initial OTA metadata")
    if raw_config.get("BOOTLOADER_APP_ROLLBACK_ENABLE"):
        slots = [p for p in rows if p["type"] == 0 and 16 <= p["subtype"] < 32]
        require(len(slots) >= 2 and all(p["bytes"] >= by_role["app"]["bytes"] for p in slots),
                "rollback requires two sufficiently large OTA slots")
    return rows


def _boot_bytes(elf, segments):
    """Check allocated, file-backed boot sections and any alignment padding in the flash payload."""
    sections = [(r["vma"], elf[r["offset"]:r["offset"] + r["size"]])
                for _, r in elf_allocated_rows(elf) if r["type"] != 8]
    require(sections, "no ESP bootloader load bytes")
    covered = 0
    for address, data in segments:
        cursor = 0
        for start, content in sorted(sections):
            if address <= start < address + len(data):
                offset = start - address
                require(cursor <= offset and not any(data[cursor:offset])
                        and data[offset:offset + len(content)] == content, "bootloader ELF differs from BIN")
                cursor = offset + len(content)
                covered += 1
        require(cursor and not any(data[cursor:]), "unowned bootloader bytes")
    require(covered == len(sections), "incomplete ESP bootloader ELF coverage")


def validate_image(raw, chip_id, *, spi_header, app_elf_sha256=None, boot_elf=None):
    """Validate standard IDF images before packaging. Signed OTA has its own verifier."""
    require(len(raw) >= 24 and raw[0] == 0xe9 and 1 <= raw[1] <= 16 and raw[23] == 1,
            "missing ESP image header, segments or appended hash")
    require(raw[2:4] == spi_header, "ESP image SPI mode, frequency or size mismatch")
    require(struct.unpack_from("<H", raw, 12)[0] == chip_id, "ESP image chip ID mismatch")
    position, checksum = 24, 0xef
    segments = []
    for index in range(raw[1]):
        require(position + 8 <= len(raw), "truncated ESP image segment header")
        address, size = struct.unpack_from("<II", raw, position)
        position += 8
        require(size % 4 == 0 and position + size <= len(raw), "truncated or invalid ESP image segment")
        if index == 0:
            app = size >= 256 and raw[position:position + 4] == struct.pack("<I", 0xabcd5432)
            require(app == (app_elf_sha256 is not None), "ESP application descriptor does not match its role")
            if app:
                # esp_app_desc_t.app_elf_sha256 begins exactly 144 bytes into the descriptor.
                require(raw[position + 144:position + 176].hex() == app_elf_sha256,
                        "ESP application ELF digest mismatch")
        if boot_elf is not None:
            segments.append((address, raw[position:position + size]))
        for byte in raw[position:position + size]:
            checksum ^= byte
        position += size
    if boot_elf is not None:
        require(len(boot_elf) >= 52 and raw[4:8] == boot_elf[24:28], "wrong ESP bootloader entry point")
        _boot_bytes(boot_elf, segments)
    end = (position + 16) & ~15
    require(end + 32 == len(raw), "unexpected ESP image length or unsupported signature extension")
    require(raw[position:end - 1] == bytes(end - 1 - position) and raw[end - 1] == checksum,
            "ESP image padding or checksum mismatch")
    require(hashlib.sha256(raw[:end]).digest() == raw[end:], "ESP image SHA-256 mismatch")
