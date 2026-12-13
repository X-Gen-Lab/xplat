"""Check actual Cortex-M ELF load addresses, vectors, runtime reservations and transport images."""
import re
import subprocess
import tempfile
from pathlib import Path

from xplat_engine.infrastructure.files import require
from xplat_engine.model.cortex_image import load_image


def check_image(plan, image, sections, symbols, tools, env):
    result = load_image(plan, (image / "app.elf").read_bytes(), (image / "app.bin").read_bytes(),
                        (image / "app.hex").read_bytes(), sections)
    by_name = {s["name"]: s for s in sections}
    names = {"_sidata", "_sdata", "_edata", "_sbss", "_ebss", "Reset_Handler"}
    values = {}
    for address, name in re.findall(r"^([a-fA-F0-9]+)\s+.*\s(\S+)$", symbols, re.M):
        if name in names:
            require(name not in values, f"duplicate startup symbol: {name}")
            values[name] = int(address, 16)
    require(values.keys() == names and result["reset_vector"] == (values["Reset_Handler"] | 1),
            "missing startup symbols or incorrect reset vector")
    require(all(value % 4 == 0 for name, value in values.items() if name != "Reset_Handler"),
            "unaligned startup word transfer")
    for name in ("data", "bss"):
        section = by_name.get("." + name)
        start, end = values["_s" + name], values["_e" + name]
        require((section is None and start == end) or (section and section["vma"] == start
                and section["size"] == end - start and (name != "data" or section["lma"] == values["_sidata"])),
                f"startup symbols disagree with .{name}")
    with tempfile.TemporaryDirectory(dir=image.parent) as folder:
        for name, flags in plan["build"]["config"]["outputs"].items():
            output = Path(folder) / name
            subprocess.run([tools["objcopy"], *flags, "app.elf", output], cwd=image, env=env, check=True)
            require(output.read_bytes() == (image / name).read_bytes(), f"{name} differs from linked ELF")
    return result
