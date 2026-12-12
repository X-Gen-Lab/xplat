"""Collect IDF artifacts using the SDK's flash roles and physical size model."""
import json
import os
import sys
from pathlib import Path
import re
import shutil
import subprocess

from xplat_engine.infrastructure.files import encoded, file_hash, require
from xplat_engine.model.build import read_json
from xplat_engine.model.flash import capacity, validate_image, validate_layout


def flash_header(python, env, chip, settings):
    # Numeric frequency codes vary by ROM (e.g. 80 MHz on C3 and C6).
    # Ask the same esptool package that generated both boot images.
    command = ("import sys; from esptool.targets import CHIP_DEFS; from esptool.cmds import FLASH_MODES;"
               " chip,mode,size,freq=sys.argv[1:]; rom=CHIP_DEFS[chip];"
               " print(bytes([FLASH_MODES[mode],rom.FLASH_SIZES[size] | rom.FLASH_FREQUENCY[freq]]).hex())")
    result = subprocess.run([python, "-I", "-c", command, chip, settings["flash_mode"],
                             settings["flash_size"], settings["flash_freq"]], env=env, capture_output=True, text=True)
    require(result.returncode == 0 and re.fullmatch("[a-f0-9]{4}", result.stdout.strip()),
            f"esptool cannot confirm SPI header for {chip}: {result.stderr[-250:]}")
    return bytes.fromhex(result.stdout.strip())


def idf_images(build_dir, image, *, python=None, env=None):
    args = read_json(build_dir / "flasher_args.json")
    config = read_json(build_dir / "config/sdkconfig.json")
    description = read_json(build_dir / "project_description.json")
    chip = config["IDF_TARGET"]
    require(chip == description["target"] == args["extra_esptool_args"]["chip"],
            "flasher chip differs from effective target")
    settings = dict(args["flash_settings"])
    if settings["flash_size"] == "keep":
        settings["flash_size"] = config["ESPTOOLPY_FLASHSIZE"]
    mode = "dout" if config.get("BOOTLOADER_FLASH_DC_AWARE") else config["ESPTOOLPY_FLASHMODE"]
    require(settings.get("flash_mode") == mode and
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
    header = flash_header(python or os.getenv("XPLAT_NATIVE_PYTHON", sys.executable), env, chip, settings)
    validate_image((image / "bootloader.bin").read_bytes(), chip_id, spi_header=header)
    validate_image((image / "app.bin").read_bytes(), chip_id, spi_header=header,
                   app_elf_sha256=file_hash(image / "app.elf"))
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
    segments = report["sections"]
    report.update(ram_usage(banks, segments))
    report.update(scope="ESP-IDF flash plan, partition table, ELF and esp-idf-size MAP analysis",
                  flash_bytes=sum(item["bytes"] for item in flash["images"]),
                  flash_capacity_bytes=capacity(flash["flash_settings"]["flash_size"]),
                  partition_reserved_bytes=sum(part["bytes"] for part in flash["partitions"]),
                  partitions=flash["partitions"], physical_bank_accounting="esp-idf-size (merged aliases)",
                  banks=banks,
                  main_task_stack_bytes=config.get("ESP_MAIN_TASK_STACK_SIZE"),
                  rtc_sections={s["name"]: s["size"] for s in segments if s["name"].startswith(".rtc")},
                  psram_bytes=plan.get("hardware", {}).get("storage", {}).get("psram_bytes"),
                  psram_enabled=config.get("SPIRAM", False),
                  size_tool_image_bytes=layout["total_size"])
    return report


def ram_usage(banks, sections):
    """Count each IDF physical bank once. File payloads are a separate measurement."""
    main = {"IRAM", "DRAM", "DIRAM", "HP SRAM", "HP core RAM"}
    retention = {"RTC FAST", "RTC SLOW", "LP RAM", "LP SRAM"}
    memory = {key: row["used"] for key, row in banks.items() if not key.startswith("Flash")}
    result = {}
    for field, names in (("internal_ram_bytes", main), ("retention_ram_bytes", retention)):
        present = names.intersection(memory)
        result[field] = sum(memory[key] for key in present) if present else None
    if main.intersection(memory) and memory.keys() <= main | retention:
        result["static_ram_bytes"] = sum(memory.values())

    code, data, copies = 0, 0, {}
    for section in sections:
        name, flags = section["name"], section["flags"]
        if "LOAD" not in flags or name.startswith(".flash") or not section["file_payload_bytes"]:
            continue
        require(name.startswith((".data", ".iram", ".dram", ".rtc", ".lp_", ".sram", ".ext_ram", ".spm."))
                and name not in copies and (("CODE" in flags) != ("DATA" in flags)),
                f"duplicate or unclassified ESP RAM payload: {name}")
        copies[name] = section["file_payload_bytes"]
        if "CODE" in flags:
            code += copies[name]
        else:
            data += copies[name]
    return dict(result, ram_load_segments=copies, ram_load_bytes=code + data,
                ram_code_copy_bytes=code, initialized_ram_copy_bytes=data)
