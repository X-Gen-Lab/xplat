#!/usr/bin/env python3
"""Cross-check an unsigned ESP-IDF app.bin, the original app.elf and resources.json.

This reader is independent of the Host backend, objdump and esptool. It verifies
file-backed sections in the nine reference builds. Physical bank usage comes
from the IDF size report and includes allocations without a file payload.
"""
import argparse
from functools import reduce
from hashlib import sha256
import json
from operator import xor
from pathlib import Path
from struct import unpack_from


def check(condition, message):
    if not condition:
        raise ValueError(message)


def sections(elf):
    check(len(elf) >= 52 and elf[:7] == b"\x7fELF\x01\x01\x01", "expected ELF32 little endian")
    kind, machine, version, entry = unpack_from("<HHII", elf, 16)
    check(kind == 2 and machine in (94, 243) and version == 1, "expected Xtensa or RISC-V executable")
    start, = unpack_from("<I", elf, 32)
    stride, count, names = unpack_from("<3H", elf, 46)
    check(stride == 40 and 0 < names < count and start >= 52 and start + stride * count <= len(elf),
          "invalid ELF section table")
    table = [unpack_from("<10I", elf, start + stride * i) for i in range(count)]
    off, size = table[names][4:6]
    check(table[names][1] == 3 and size and off + size <= len(elf), "invalid ELF string table")
    strings = elf[off:off + size]
    result = {}
    for index, kind, flags, address, pos, length, *_ in table:
        if not length or not flags & 2 or kind == 8:  # Exclude non-ALLOC and SHT_NOBITS.
            continue
        end = strings.find(b"\0", index)
        check(0 < index < end and pos + length <= len(elf) and address + length <= 2**32,
              "invalid ELF section range")
        name = strings[index:end].decode("ascii")
        check(name not in result, f"duplicate ELF payload {name}")
        result[name] = (address, elf[pos:pos + length], bool(flags & 4))
    return entry, result


def segments(app, entry):
    check(len(app) >= 24 and app[0] == 0xe9 and 0 < app[1] <= 16 and app[23] in (0, 1),
          "invalid ESP application header")
    check(unpack_from("<I", app, 4)[0] == entry, "ELF/BIN entry point differs")
    pos, checksum, chunks = 24, 0xef, []
    for _ in range(app[1]):
        check(pos + 8 <= len(app), "truncated ESP segment header")
        address, length = unpack_from("<II", app, pos)
        pos += 8
        check(pos + length <= len(app) and address + length <= 2**32 and not length % 4,
              "invalid ESP segment range")
        data = app[pos:pos + length]
        checksum = reduce(xor, data, checksum)
        if address and length:
            chunks.append((address, data))
        else:
            check(not any(data), "nonzero ESP alignment segment")
        pos += length
    # esp_image_format aligns the byte after the XOR checksum to 16 bytes.
    last = pos | 15
    check(len(app) == last + 1 + app[23] * 32, "unexpected ESP application length")
    check(not any(app[pos:last]) and app[last] == checksum, "invalid ESP padding or checksum")
    if app[23]:
        check(sha256(app[:last + 1]).digest() == app[last + 1:], "invalid ESP application digest")
    chunks.sort()
    for (address, data), (other, _) in zip(chunks, chunks[1:]):
        check(address + len(data) <= other, "overlapping BIN segments")
    return chunks


def compare_payloads(table, chunks, elf_hash):
    # esp_app_desc_t.app_elf_sha256 is filled by elf2image after the ELF is linked.
    descriptor = ".flash.appdesc"
    check(descriptor in table, "missing ESP application descriptor")
    info = table[descriptor][1]
    check(info[:4] == b"\x32\x54\xcd\xab" and info[144:176] == bytes(32),
          "unexpected ESP application descriptor")
    ordered = []
    for name, (address, data, _) in table.items():
        if name == descriptor:
            data = data[:144] + elf_hash + data[176:]
        ordered.append((address, name, data))
    ordered.sort()
    for (address, name, data), (other, _, _) in zip(ordered, ordered[1:]):
        check(address + len(data) <= other, f"overlapping ELF payload at {name}")
    # One section can cross several non-adjacent BIN records. Compare by VMA.
    seen = {name: 0 for name in table}
    for base, segment in chunks:
        cursor = base
        for address, name, data in ordered:
            lo = max(address, base)
            hi = min(address + len(data), base + len(segment))
            if hi <= lo:
                continue
            check(not any(segment[cursor - base:lo - base]), f"unexpected BIN data before {name}")
            check(segment[lo - base:hi - base] == data[lo - address:hi - address],
                  f"ELF/BIN content differs for {name} at {lo:#x}")
            cursor = hi
            seen[name] += hi - lo
        check(not any(segment[cursor - base:]), f"unexpected BIN data after {cursor:#x}")
    for name, length in seen.items():
        check(length == len(table[name][1]), f"incomplete BIN payload for {name}")


def bank_totals(resources):
    main = {"IRAM", "DRAM", "DIRAM", "HP SRAM", "HP core RAM"}
    retention = {"RTC FAST", "RTC SLOW", "LP RAM", "LP SRAM"}
    banks = resources.get("banks")
    check(isinstance(banks, dict) and main.intersection(banks), "missing IDF RAM bank measurements")
    usage = {}
    for name, row in banks.items():
        check(isinstance(name, str) and isinstance(row, dict) and row.get("name") == name,
              f"invalid IDF bank {name}")
        if name.startswith("Flash"):
            continue
        used, total, free = (row.get(k) for k in ("used", "total", "free"))
        check(all(type(n) is int and n >= 0 for n in (used, total, free)) and used + free == total,
              f"invalid IDF bank usage for {name}")
        parts = row.get("parts")
        check(isinstance(parts, dict) and all(isinstance(p, dict) and type(p.get("size")) is int
              and p["size"] >= 0 for p in parts.values()) and sum(p["size"] for p in parts.values()) == used,
              f"IDF bank parts disagree for {name}")
        usage[name] = used
    check(usage.keys() <= main | retention, f"unknown RAM banks {sorted(usage.keys() - main - retention)}")
    return {"internal_ram_bytes": sum(usage[k] for k in usage.keys() & main),
            "retention_ram_bytes": (sum(usage[k] for k in usage.keys() & retention)
                                    if usage.keys() & retention else None),
            "static_ram_bytes": sum(usage.values())}


def audit(resources, elf_bytes, app_bytes):
    """Return measured counts and digests, raising ValueError for any inconsistent input."""
    check(isinstance(resources, dict) and isinstance(elf_bytes, bytes) and isinstance(app_bytes, bytes),
          "expected resource report and ELF/BIN bytes")
    entry, table = sections(elf_bytes)
    chunks = segments(app_bytes, entry)
    elf_hash = sha256(elf_bytes)
    compare_payloads(table, chunks, elf_hash.digest())
    sections_report = resources.get("sections")
    check(isinstance(sections_report, list), "missing resource sections")
    seen, ram = set(), {}
    code = initialized = flash = 0
    for row in sections_report:
        check(isinstance(row, dict) and isinstance(row.get("flags"), list) and isinstance(row.get("name"), str),
              "invalid resource section")
        name, flags = row["name"], row["flags"]
        if "LOAD" not in flags or row.get("size") == 0:
            check(row.get("file_payload_bytes") == 0, f"unexpected file payload {name}")
            continue
        check(name in table and name not in seen, f"unknown or duplicate LOAD section {name}")
        seen.add(name)
        address, raw, executable = table[name]
        length = len(raw)
        check(address == row.get("vma") == row.get("lma") and
              length == row.get("size") == row.get("file_payload_bytes"), f"ELF metadata differs for {name}")
        check("ALLOC" in flags and ("CODE" in flags) == executable and ("DATA" in flags) != executable,
              f"ELF flags differ for {name}")
        if name.startswith(".flash"):
            flash += length
        else:
            ram[name] = length
            if executable:
                code += length
            else:
                initialized += length
    check(seen == table.keys(), f"missing resource payload {sorted(table.keys() - seen)}")
    totals = bank_totals(resources)
    spm_bytes = sum(v for k, v in ram.items() if k.startswith(".spm."))
    if spm_bytes:
        check(resources["banks"].get("HP core RAM", {}).get("used", 0) >= spm_bytes,
              "HP core RAM does not cover the SPM payload")
    expected = dict(totals, application_bytes=len(app_bytes), ram_load_segments=ram,
                    ram_code_copy_bytes=code, initialized_ram_copy_bytes=initialized, ram_load_bytes=code + initialized)
    for field, value in expected.items():
        check(field in resources and type(resources[field]) is type(value) and resources[field] == value,
              f"{field} disagrees with measured payload or bank totals")
    return dict(expected, elf_sha256=elf_hash.hexdigest(), app_sha256=sha256(app_bytes).hexdigest(),
                flash_payload_bytes=flash, section_payload_bytes=flash + code + initialized,
                spm_payload_bytes=spm_bytes,
                verified_sections=len(table), mapped_segments=len(chunks))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("image", type=Path, help="directory containing app.elf, app.bin and resources.json")
    folder = parser.parse_args().image
    try:
        result = audit(json.loads((folder / "resources.json").read_bytes()),
                       (folder / "app.elf").read_bytes(), (folder / "app.bin").read_bytes())
    except (OSError, ValueError) as error:
        parser.error(str(error))
    print(json.dumps(result, sort_keys=True, indent=2))


if __name__ == "__main__":
    main()
