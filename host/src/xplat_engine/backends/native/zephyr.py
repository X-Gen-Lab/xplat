"""Delegate a frozen application to Zephyr and reconcile native board outputs."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

from xplat_engine.backends import gnu
from xplat_engine.backends.native.configuration import kconfig_values
from xplat_engine.backends.native.contract import cmake_string
from xplat_engine.infrastructure.files import file_hash, require
from xplat_engine.model.native_sdk import RELEASES, release_name, source_identity


def write_project(plan, stage, tools, args):
    project = stage / "native-project"
    config = plan["build"]["config"]
    source_dir = project
    source_list = " ".join(cmake_string(os.path.relpath(stage / key, source_dir)) for key in plan["sources"])
    include_list = " ".join(cmake_string(os.path.relpath(stage / key, source_dir)) for key in plan["include_dirs"])
    conf = plan["build"]["files"].get("kconfig")
    stage_map = cmake_string(f"-ffile-prefix-map={stage}=/XPLAT")
    # Apply the prefix mapping to both Zephyr's kernel and its native runner.
    sdk_map = cmake_string("-ffile-prefix-map=" + str(tools["sdk"]) + "=/ZEPHYR")
    prefix_maps = f"{stage_map} {sdk_map}"
    modules = []
    simulator_flags = f'target_compile_options(native_simulator INTERFACE {prefix_maps})\n'
    if "zephyr_modules" in tools:
        simulator_flags = ""
        module_root = tools["zephyr_modules"]
        modules = [str(path) for path in sorted(module_root.iterdir())]
        require(all(";" not in path for path in modules), "unsupported Zephyr module path")
        prefix_maps += " " + cmake_string(f"-ffile-prefix-map={module_root}=/MODULES")
        toolchain = tools["cc"].resolve().parent.parent
        prefix_maps += " " + cmake_string(f"-ffile-prefix-map={toolchain}=/TOOLCHAIN")
        for root, label in ((stage, "XPLAT"), (tools["sdk"], "ZEPHYR"), (module_root, "MODULES")):
            require("," not in str(root), "Zephyr GNU assembler paths cannot contain commas")
            prefix_maps += " " + cmake_string(f"-Wa,--debug-prefix-map={root}=/{label}")
        args.append("-DDTC=" + str(tools["dtc"]))
    top = ('find_package(Zephyr REQUIRED HINTS "$ENV{ZEPHYR_BASE}")\nproject(xplat_native)\n'
           f'zephyr_compile_options({prefix_maps})\n'
           f'{simulator_flags}'
           f'target_sources(app PRIVATE {source_list})\ntarget_include_directories(app PRIVATE {include_list})\n')
    args.extend(["-DBOARD=" + config["board"], "-DPython3_EXECUTABLE=" + str(tools["python"]),
                 "-DBUILD_VERSION=" + config["sdk_commit"][:12], "-DUSER_CACHE_DIR=" + str(stage / "zephyr-cache"),
                 "-DZEPHYR_MODULES=" + ";".join(modules), "-DZEPHYR_EXTRA_MODULES="])
    (project / "prj.conf").write_bytes((stage / conf).read_bytes() if conf else b"")
    (project / "CMakeLists.txt").write_text("cmake_minimum_required(VERSION 3.20)\n" + top)


def check_board(plan, directory, tools):
    config = plan["build"]["config"]
    name = release_name(config)
    source_identity(name, RELEASES[name], tools["zephyr_modules"])
    board = tools["zephyr_board"]
    effective = kconfig_values(directory / "zephyr/.config")
    require(effective.get("CONFIG_BOARD") == '"' + config["board"] + '"'
            and effective.get("CONFIG_SOC") == '"' + board["soc"] + '"'
            and effective.get("CONFIG_ARM") == "y" and effective.get("CONFIG_FPU", "n") == "n",
            "Zephyr Kconfig selected an unexpected board, SoC or ABI")
    dts = (directory / "zephyr/zephyr.dts").read_text()
    require(f'compatible = "{board["compatible"]}";' in dts,
            "Zephyr Devicetree does not describe the selected board")
    clock = effective.get("CONFIG_SYS_CLOCK_HW_CYCLES_PER_SEC")
    require(type(clock) is int and 0 < clock <= plan["hardware"]["soc"]["clocks"]["cpu"]["max_hz"],
            "Zephyr system clock exceeds the SoC limit")


def board_images(directory, image, tools, env):
    elf = directory / "zephyr/zephyr.elf"
    with elf.open("rb") as stream:
        header = stream.read(20)
    require(header[:6] == b"\x7fELF\x01\x01" and header[18:20] == b"\x28\x00",
            "Zephyr firmware must be little-endian 32-bit ARM ELF")
    shutil.copy2(elf, image / "app.elf")
    with tempfile.TemporaryDirectory(dir=directory) as tmp:
        for suffix, fmt in (("bin", "binary"), ("hex", "ihex")):
            output = directory / ("zephyr/zephyr." + suffix)
            expected = Path(tmp) / ("check." + suffix)
            subprocess.run([tools["objcopy"], "-O", fmt, elf, expected], env=env, check=True)
            require(output.stat().st_size and output.read_bytes() == expected.read_bytes(),
                    f"Zephyr {suffix} contents differ from ELF")
            shutil.copy2(output, image / ("app." + suffix))


def inspect_board(plan, image, tools, env):
    config = dict(plan["build"]["config"], memory_regions={"flash": ["FLASH"], "ram": ["RAM"]})
    view = dict(plan, build=dict(plan["build"], config=config))
    report = gnu.inspect(view, image, tools, env)
    require(report["flash_bytes"] == (image / "app.bin").stat().st_size, "Zephyr flash extent differs from BIN")
    return {**report, "scope": "Zephyr board firmware", "board": config["board"],
            "image_sha256": {name: file_hash(image / name) for name in ("app.elf", "app.bin", "app.hex")}}
