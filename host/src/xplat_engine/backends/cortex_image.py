"""Check actual Cortex-M ELF load addresses, vectors, runtime reservations and transport images."""
import re
import struct
import subprocess
import tempfile
from pathlib import Path

from xplat_engine.infrastructure.files import require


def check_image(plan, image, sections, symbols, tools, env):
    layout = plan["build"]["layout"]
    origin = layout["origin"]
    limit = origin + layout["size"]
    memory = plan["hardware"]["memory"]
    ram = memory[layout["ram"]]
    top = ram["origin"] + ram["size"]
    by_name = {s["name"]: s for s in sections}
    require(len(by_name) == len(sections), "duplicate ELF section names")
    vector = by_name.get(".isr_vector", {})
    require(vector.get("lma") == vector.get("vma") == origin and "LOAD" in vector["flags"]
            and vector["size"] >= 64, "wrong Cortex-M vector location or size")
    # VTOR requires alignment to at least the next power of two above the table.
    require(origin % max(128, 1 << (vector["size"] - 1).bit_length()) == 0,
            "misaligned vector base for the linked interrupt table")
    stack = by_name.get(".stack", {})
    require(stack.get("size") == layout["stack"] and stack["vma"] + stack["size"] == top,
            "ELF main stack reservation disagrees with layout")
    require(by_name.get(".heap", {}).get("size", 0) == layout["heap"], "ELF heap reservation disagrees with layout")
    for section in sections:
        if "LOAD" in section["flags"]:
            require(origin <= section["lma"] and section["lma"] + section["size"] <= limit,
                    f"{section['name']} load exceeds selected partition")
        if section["name"] in {".dma", ".noinit", ".stack", ".heap", ".bss"}:
            require("LOAD" not in section["flags"], f"unexpected loaded section {section['name']}")
        if section["name"] == ".dma":
            require(all(p["window"] == layout["dma_bank"] for p in section["placements"])
                    and section["vma"] % layout["alignment"] == section["size"] % layout["alignment"] == 0,
                    "misplaced or misaligned DMA section")
    binary = (image / "app.bin").read_bytes()
    require(64 <= len(binary) <= layout["size"], "invalid flash image extent")
    msp, reset = struct.unpack_from("<II", binary)
    require(msp == top and msp % 8 == 0, "incorrect initial stack pointer")
    match = re.search(r"^([a-fA-F0-9]+)\s+.*\bReset_Handler$", symbols, re.M)
    require(match and reset == (int(match[1], 16) | 1) and origin < reset < origin + len(binary),
            "incorrect Thumb reset vector")
    require(any("CODE" in s["flags"] and s["vma"] <= (reset & ~1) < s["vma"] + s["size"]
                for s in sections), "reset vector outside executable code")
    with tempfile.TemporaryDirectory(dir=image.parent) as folder:
        for name, flags in plan["build"]["config"]["outputs"].items():
            output = Path(folder) / name
            subprocess.run([tools["objcopy"], *flags, "app.elf", output], cwd=image, env=env, check=True)
            require(output.read_bytes() == (image / name).read_bytes(), f"{name} differs from linked ELF")
    return dict(vector_base=origin, initial_msp=msp, reset_vector=reset,
                heap_reservation_bytes=layout["heap"], binary_extent_bytes=len(binary))
