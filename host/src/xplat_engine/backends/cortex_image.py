"""Check actual Cortex-M ELF load addresses, vectors, runtime reservations and transport images."""
import subprocess
import tempfile
from pathlib import Path

from xplat_engine.infrastructure.files import require
from xplat_engine.model.cortex_image import load_image


def check_image(plan, image, sections, tools, env):
    result = load_image(plan, (image / "app.elf").read_bytes(), (image / "app.bin").read_bytes(),
                        (image / "app.hex").read_bytes(), sections)
    with tempfile.TemporaryDirectory(dir=image.parent) as folder:
        for name, flags in plan["build"]["config"]["outputs"].items():
            output = Path(folder) / name
            subprocess.run([tools["objcopy"], *flags, "app.elf", output], cwd=image, env=env, check=True)
            require(output.read_bytes() == (image / name).read_bytes(), f"{name} differs from linked ELF")
    return result
