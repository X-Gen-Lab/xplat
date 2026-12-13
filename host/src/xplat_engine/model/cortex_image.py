"""The load contract of an XPlat-linked Cortex-M executable, also used offline."""
import struct

from xplat_engine.infrastructure.files import require
from xplat_engine.infrastructure.toolchain import elf_allocated, intel_hex


def load_segments(elf, origin, binary):
    """Map only explicit file bytes. Used by the SDK and the standalone boot project."""
    require(len(elf) >= 52 and elf[:7] == b"\x7fELF\x01\x01\x01", "expected little-endian ELF32")
    kind, arch, version, entry, phoff, _, flags, header, stride, count = struct.unpack_from("<HHIIIIIHHH", elf, 16)
    require((kind, arch, version, header, stride) == (2, 40, 1, 52, 32) and flags >> 24 == 5
            and phoff >= header and phoff + count * stride <= len(elf), "invalid Arm executable header")
    require(entry == int.from_bytes(binary[4:8], "little"), "entry differs from reset vector")
    result = []
    for pos in range(phoff, phoff + count * stride, stride):
        kind, offset, run, load, size, memory, flags, align = struct.unpack_from("<8I", elf, pos)
        if kind != 1:
            continue
        # The linker emits no implicit zero fill. CMSIS alone initializes BSS.
        require(size == memory and offset + size <= len(elf), "unsupported PT_LOAD extent or zero fill")
        if not size:
            continue
        require(align and not align & (align - 1) and (run - offset) % align == 0,
                "invalid PT_LOAD alignment")
        index = load - origin
        require(0 <= index and index + size <= len(binary), "PT_LOAD outside partition payload")
        require(elf[offset:offset + size] == binary[index:index + size], "PT_LOAD differs from binary")
        result.append(dict(offset=offset, vma=run, lma=load, size=size, flags=flags, alignment=align))
    result.sort(key=lambda s: s["lma"])
    cursor = origin
    for segment in result:
        start = segment["lma"]
        require(start >= cursor and not any(binary[cursor - origin:start - origin]),
                "overlapping PT_LOAD or nonzero gap")
        cursor = start + segment["size"]
    require(result and result[0]["lma"] == origin and cursor == origin + len(binary),
            "binary does not cover exactly the load image")
    return result


def load_image(plan, elf, binary, transport, sections):
    """Reconcile file offsets, section load/run coordinates, startup and partition ownership."""
    layout = plan["build"]["layout"]
    origin = layout["origin"]
    memory = plan["hardware"]["memory"]
    ram = memory[layout["ram"]]
    top = ram["origin"] + ram["size"]
    owner = layout["partitions"][plan["image"]]
    prefix = owner.get("reserved_prefix", 0)
    require(origin == memory["flash"]["origin"] + owner["offset"] + prefix
            and layout["size"] == owner["size"] - prefix and 64 <= len(binary) <= layout["size"],
            "invalid flash image extent or owner")
    by_name = {s["name"]: s for s in sections}
    allocated = elf_allocated(elf)
    require(len(by_name) == len(sections) and by_name.keys() == allocated.keys(), "ELF section set differs")
    segments = load_segments(elf, origin, binary)
    loaded = []
    for name, raw in allocated.items():
        section = by_name[name]
        size, vma, lma = section["size"], section["vma"], section["lma"]
        require((raw["size"], raw["vma"], raw["type"] != 8) == (size, vma, "LOAD" in section["flags"]),
                f"{name}: ELF coordinates differ from report")
        if name in {".dma", ".noinit", ".stack", ".heap", ".bss"}:
            require(raw["type"] == 8, f"unexpected loaded section {name}")
        if name in {".data", ".bss"}:
            require((vma | size | (lma if name == ".data" else 0)) % 4 == 0
                    and ram["origin"] <= vma < vma + size <= top - layout["stack"],
                    f"{name}: invalid startup word range")
        if raw["type"] == 8:
            continue
        require((name == ".data") == (vma != lma), f"{name}: unexpected runtime address")
        owners = [s for s in segments if 0 <= lma - s["lma"] <= s["size"] - size
                  and lma - s["lma"] == vma - s["vma"] == raw["offset"] - s["offset"]]
        require(len(owners) == 1, f"{name}: no unique PT_LOAD mapping")
        loaded.append((lma, lma + size, owners[0]))
    require(".isr_vector" in by_name and ".text" in by_name, "missing vector or code")
    cursor = origin
    for start, end, _ in sorted(loaded, key=lambda item: item[0]):
        require(cursor <= start and not any(binary[cursor - origin:start - origin]), "invalid section overlap or gap")
        cursor = end
    for segment in segments:
        spans = [(a, b) for a, b, owner in loaded if owner is segment]
        require(spans and min(spans)[0] == segment["lma"] and max(spans)[1] == segment["lma"] + segment["size"],
                "PT_LOAD includes unowned bytes")
    vector = by_name[".isr_vector"]
    require(vector["lma"] == vector["vma"] == origin and "LOAD" in vector["flags"] and vector["size"] >= 64
            and origin % max(128, 1 << (vector["size"] - 1).bit_length()) == 0, "invalid vector base or size")
    msp, reset = struct.unpack_from("<II", binary)
    encoded = intel_hex(transport, entry=reset)
    require(len(encoded) == sum(end - start for start, end, _ in loaded)
            and all(encoded.get(addr) == binary[addr - origin]
                    for start, end, _ in loaded for addr in range(start, end)),
            "Intel HEX differs from ELF load bytes")
    require(msp == top and msp % 8 == 0, "incorrect initial stack pointer")
    require(reset & 1 and any(raw["flags"] & 4 and raw["vma"] <= (reset & ~1) < raw["vma"] + raw["size"]
                              for raw in allocated.values()), "reset vector outside executable code")
    stack = by_name.get(".stack", {})
    require(stack.get("size") == layout["stack"] and stack["vma"] + stack["size"] == top,
            "ELF main stack reservation disagrees with layout")
    require(by_name.get(".heap", {}).get("size", 0) == layout["heap"], "ELF heap reservation disagrees with layout")
    dma = by_name.get(".dma")
    if dma:
        require(all(p["window"] == layout["dma_bank"] for p in dma["placements"])
                and dma["vma"] % layout["alignment"] == dma["size"] % layout["alignment"] == 0,
                "misplaced or misaligned DMA section")
    return dict(vector_base=origin, initial_msp=msp, reset_vector=reset, load_segments=segments,
                heap_reservation_bytes=layout["heap"], binary_extent_bytes=len(binary))
