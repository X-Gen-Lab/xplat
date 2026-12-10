"""Run the selected native bootloader and application against the ESP32-S3 UART model."""
import os
from pathlib import Path
import shutil
import subprocess
import sys

from xplat_engine.common import file_hash
from xplat_engine.manifest import ProjectError


def execute(plan, image, platform_root, env):
    files = plan["test"].get("files", {})
    if set(files) != {"probe", "vectors"} or files.get("probe") != "platform/ports/esp32s3/qemu_probe.py":
        raise ProjectError("ESP32-S3 executor requires the shipped UART probe")
    qemu = shutil.which(os.environ.get("XPLAT_ESP_QEMU", "qemu-system-xtensa"), path=env["PATH"])
    if not qemu:
        raise ProjectError("ESP32-S3 executor requires Espressif qemu-system-xtensa")
    stage = image.parent
    vectors = stage / files["vectors"]
    result = subprocess.run([sys.executable, "-I", stage / files["probe"], "--qemu", qemu,
                             "--evidence", image, "--vectors", vectors], env=env, text=True,
                            capture_output=True, timeout=90)
    if result.returncode:
        raise ProjectError(f"ESP32-S3 UART replay failed: {result.stdout[-500:]} {result.stderr[-500:]}")
    return {"level": "model", "model": "esp32s3", "vector_sha256": file_hash(vectors),
            "qemu_sha256": file_hash(Path(qemu)), "exit_code": result.returncode}
