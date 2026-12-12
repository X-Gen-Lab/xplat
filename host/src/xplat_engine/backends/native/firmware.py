"""Collect ESP-IDF firmware outputs and report their measured resource use."""
import json
import shutil

from xplat_engine.infrastructure.files import encoded, require


def idf_images(build_dir, image):
    args = json.loads((build_dir / "flasher_args.json").read_bytes())
    shutil.copy2(build_dir / "xplat_native.elf", image / "app.elf")
    flat = {}
    names = {"xplat_native.bin": "app.bin", "bootloader/bootloader.bin": "bootloader.bin",
             "partition_table/partition-table.bin": "partition-table.bin"}
    for offset, source in args["flash_files"].items():
        require(source in names, f"unsupported ESP-IDF flash output: {source}")
        dest = names[source]
        shutil.copy2(build_dir / source, image / dest)
        flat[offset] = dest
    require(set(flat.values()) == set(names.values()), "incomplete ESP-IDF flash outputs")
    (image / "flasher_args.json").write_bytes(encoded({"flash_settings": args["flash_settings"], "flash_files": flat}))


def inspect(plan, image, tools, env, report):
    return {**report, "application_bytes": (image / "app.bin").stat().st_size, "scope": "ESP-IDF application binary"}
