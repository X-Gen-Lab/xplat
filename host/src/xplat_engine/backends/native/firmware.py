"""Collect IDF artifacts using the SDK's flash roles and physical size model."""
import json
from pathlib import Path
import re
import shutil
import subprocess

from xplat_engine.infrastructure.files import encoded, file_hash, require
from xplat_engine.model.build import read_json
from xplat_engine.model.flash import capacity, validate_image, validate_layout


def idf_images(build_dir, image):
    args = read_json(build_dir / "flasher_args.json")
    config = read_json(build_dir / "config/sdkconfig.json")
    description = read_json(build_dir / "project_description.json")
    chip = config["IDF_TARGET"]
    require(chip == description["target"] == args["extra_esptool_args"]["chip"],
            "flasher chip differs from effective target")
    settings = dict(args["flash_settings"])
    if settings["flash_size"] == "keep":
        settings["flash_size"] = config["ESPTOOLPY_FLASHSIZE"]
    require(settings.get("flash_mode") == config["ESPTOOLPY_FLASHMODE"] and
            settings.get("flash_freq") == config["ESPTOOLPY_FLASHFREQ"],
            "flasher mode or clock differs from SDK configuration")
    roles = {}
    for role, item in args.items():
        if isinstance(item, dict) and "offset" in item and "file" in item:
            require(re.fullmatch("[A-Za-z0-9_.-]+", role) and item.get("encrypted") in (False, "false"),
                    f"unapproved flash image role or encryption: {role}")
            require(item["file"] not in roles, "duplicate image path in flash plan")
            roles[item["file"]] = (role, int(item["offset"], 0))
    files = args["flash_files"]
    require(set(roles) == set(files.values()) and len(roles) == len(files),
            "flash files must match the SDK's explicit image roles")
    entries, flat, payloads = [], {}, {}
    for address, source in files.items():
        role, offset = roles[source]
        require(int(address, 0) == offset, f"conflicting offsets for {role}")
        path = build_dir / source
        require(not Path(source).is_absolute() and path.resolve() == path and path.is_file(),
                f"flash file is not a local regular input: {source}")
        if role == "app":
            require(source == description["app_bin"], "flasher application differs from SDK project")
        name = (role if role in ("app", "bootloader", "partition-table", "otadata") else "data-" + role) + ".bin"
        require(name not in payloads, "duplicate image role")
        payloads[name] = path
        flat[hex(offset)] = name
        entries.append({"role": role, "offset": offset, "file": name, "sha256": file_hash(path),
                        "bytes": path.stat().st_size})
    require("partition-table.bin" in payloads, "missing partition table")
    rows = validate_layout(entries, payloads["partition-table.bin"].read_bytes(), settings, config)
    entries.sort(key=lambda entry: entry["offset"])
    for name, path in payloads.items():
        shutil.copyfile(path, image / name)
    for entry in entries:
        require(file_hash(image / entry["file"]) == entry["sha256"], "image changed during collection")
    require(description["app_elf"] == "xplat_native.elf", "wrong application ELF")
    shutil.copyfile(build_dir / description["app_elf"], image / "app.elf")
    chip_id = config["IDF_FIRMWARE_CHIP_ID"]
    validate_image((image / "bootloader.bin").read_bytes(), chip_id)
    validate_image((image / "app.bin").read_bytes(), chip_id, app_elf_sha256=file_hash(image / "app.elf"))
    shutil.copyfile(build_dir.parent / "native-project/sdkconfig", image / "sdkconfig")
    (image / "flasher_args.json").write_bytes(encoded({"flash_settings": settings, "flash_files": flat}))
    (image / "flash-plan.json").write_bytes(encoded({"schema": 1, "chip": chip, "flash_settings": settings,
                                                     "partitions": rows, "images": entries}))


def inspect(plan, image, tools, env, report):
    report.update(application_bytes=(image / "app.bin").stat().st_size, scope="ESP-IDF application binary")
    if not (image / "flash-plan.json").is_file():
        return report  # ELF-only inspection cannot establish physical budgets.
    flash = read_json(image / "flash-plan.json")
    build = image.parent / "native-build"
    layout = json.loads(subprocess.check_output(
        [tools["python"], "-I", "-m", "esp_idf_size", "--ng", "--format", "json2", build / "xplat_native.map"],
        env=env))
    config = read_json(build / "config/sdkconfig.json")
    require(layout["layout"] and layout["total_size"] > 0, "no IDF size measurements")
    banks = {}
    for area in layout["layout"]:
        name = area["name"]
        require(name not in banks and type(area["used"]) is int and 0 <= area["used"],
                "duplicate or invalid physical memory region")
        banks[name] = area
    # IDF resolves primary/secondary windows (DIRAM) before computing these totals.
    # Do not add alias, dummy or load-copy section sizes to the physical totals.
    ram = {name: area["used"] for name, area in banks.items() if name in ("IRAM", "DRAM", "DIRAM")}
    segments = report["sections"]
    loads = [s for s in segments if "LOAD" in s["flags"] and s["name"].startswith(
        (".data", ".iram", ".dram", ".rtc", ".lp_", ".sram", ".ext_ram"))]
    copies = {s["name"]: s["file_payload_bytes"] for s in loads}
    report.update(scope="ESP-IDF flash plan, partition table, ELF and esp-idf-size MAP analysis",
                  flash_bytes=sum(item["bytes"] for item in flash["images"]),
                  flash_capacity_bytes=capacity(flash["flash_settings"]["flash_size"]),
                  partition_reserved_bytes=sum(part["bytes"] for part in flash["partitions"]),
                  partitions=flash["partitions"], physical_bank_accounting="esp-idf-size (merged aliases)",
                  banks=banks, internal_ram_bytes=sum(ram.values()) if ram else None,
                  main_task_stack_bytes=config.get("ESP_MAIN_TASK_STACK_SIZE"),
                  rtc_sections={s["name"]: s["size"] for s in segments if s["name"].startswith(".rtc")},
                  psram_bytes=plan.get("hardware", {}).get("storage", {}).get("psram_bytes"),
                  psram_enabled=config.get("SPIRAM", False),
                  ram_load_segments=copies, ram_load_bytes=sum(copies.values()),
                  ram_code_copy_bytes=sum(s["file_payload_bytes"] for s in loads if "CODE" in s["flags"]),
                  initialized_ram_copy_bytes=sum(s["file_payload_bytes"] for s in loads if "DATA" in s["flags"]),
                  size_tool_image_bytes=layout["total_size"])
    if ram and all(name.startswith("Flash") or name in ram for name in banks):
        report["static_ram_bytes"] = sum(ram.values())
    return report
