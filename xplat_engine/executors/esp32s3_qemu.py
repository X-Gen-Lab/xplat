"""Run the selected native bootloader and application against the ESP32-S3 UART model."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

from xplat_engine.common import file_hash
from xplat_engine.manifest import ProjectError


def model_tools(env):
    binary = shutil.which(os.environ.get("XPLAT_ESP_QEMU", "qemu-system-xtensa"), path=env["PATH"])
    if not binary:
        return {}
    qemu = Path(binary).absolute()
    directories = subprocess.check_output([qemu, "-L", "help"], env=env, text=True, timeout=10).splitlines()
    for directory in directories:
        rom = Path(directory.strip()) / "esp32s3_rev0_rom.bin"
        if rom.is_absolute() and rom.is_file():
            return {"qemu": qemu, "rom": rom.resolve()}
    return {"qemu": qemu}


def tool_identity(plan, env):
    return {role: file_hash(path) for role, path in model_tools(env).items()}


def execute(plan, image, platform_root, env):
    files = plan["test"].get("files", {})
    if set(files) != {"probe", "vectors"} or files.get("probe") != "platform/ports/esp32s3/qemu_probe.py":
        raise ProjectError("ESP32-S3 executor requires the shipped UART probe")
    model = model_tools(env)
    if model.keys() != {"qemu", "rom"}:
        raise ProjectError("ESP32-S3 executor requires Espressif qemu-system-xtensa and its boot ROM")
    stage = image.parent
    vectors = stage / files["vectors"]
    observations = stage / "esp32s3-observations.json"
    result = subprocess.run([sys.executable, "-I", stage / files["probe"], "--qemu", model["qemu"],
                             "--rom", model["rom"], "--evidence", image, "--vectors", vectors,
                             "--observations", observations], env=env, text=True,
                            capture_output=True, timeout=90)
    if result.returncode:
        raise ProjectError(f"ESP32-S3 UART replay failed: {result.stdout[-500:]} {result.stderr[-500:]}")
    return {"level": "model", "model": "esp32s3", "vector_sha256": file_hash(vectors),
            "qemu_sha256": file_hash(model["qemu"]), "rom_sha256": file_hash(model["rom"]),
            "observations": json.loads(observations.read_bytes()), "exit_code": result.returncode}
