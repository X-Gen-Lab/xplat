"""Execute a frozen native build plan and revalidate it before publication."""
import shutil
import subprocess

from xplat_engine.backends.inputs import check_symbol_dependencies
from xplat_engine.backends.native import components, cube, firmware, zephyr
from xplat_engine.backends.native.configuration import check_kconfig, native_config
from xplat_engine.backends.native.contract import NativeBuild, cmake_string
from xplat_engine.backends.native.environment import native_env, python_identity, sdk_identity
from xplat_engine.backends.native.esp_idf import check_elf
from xplat_engine.backends.native.input_audit import (
    audit_includes, audit_linker_inputs, cmake_inputs, configuration_inputs, configured_units,
    copy_link_map, project_units,
)
from xplat_engine.backends.native.toolchain import (
    cmake_program, compiler_include_roots, compiler_programs, compiler_runtime_inputs, include_inputs, probe as probe_runtime,
)
from xplat_engine.infrastructure.files import require
from xplat_engine.infrastructure.toolchain import allocated_elf_sections, object_symbols


def probe(plan, env):
    return cube.probe(plan, env) if "cube" in plan else probe_runtime(plan, env)


def prepare(plan, stage, tools, env):
    if "cube" in plan:
        return cube.prepare(plan, stage, tools, env)
    config = native_config(plan)
    idf = config["framework"] == "esp-idf"
    project = stage / "native-project"
    build_dir = stage / "native-build"
    project.mkdir()
    native = native_env(config, stage, tools, env)
    args = [tools["cmake"], "-S", project, "-B", build_dir, "-GNinja", "-DCMAKE_EXPORT_COMPILE_COMMANDS=ON",
            "-DCMAKE_MAKE_PROGRAM=" + str(tools["ninja"])]
    conf = plan["build"]["files"].get("kconfig")
    adapter = components if idf else zephyr
    adapter.write_project(plan, stage, tools, args)
    query = build_dir / ".cmake/api/v1/query"
    query.mkdir(parents=True)
    (query / "cmakeFiles-v1").touch()
    subprocess.run(args, check=True, env=native)
    units, commands = configured_units(plan, stage, tools, build_dir)
    if idf:
        components.check_project(plan, stage)
    elif conf:
        check_kconfig(stage / conf, build_dir / "zephyr/.config")
    inputs = configuration_inputs(build_dir, project, tools["sdk"], idf, tools.get("zephyr_modules"))
    if "zephyr_board" in tools:
        zephyr.check_board(plan, build_dir, tools)
    if idf:
        require(inputs["sdk_target"] == config["board"], "effective ESP-IDF target differs from the frozen plan")
    inputs.update(source_units=sorted(units.values()), source_commands_sha256=commands,
                  source_date_epoch=native["SOURCE_DATE_EPOCH"])
    return NativeBuild(build_dir, native, units, inputs), inputs


def verify_inputs(plan, stage, prepared, tools, env):
    if "cube" in plan:
        return cube.verify_inputs(plan, stage, prepared, tools, env)
    require(configured_units(plan, stage, tools, prepared.directory) ==
            (prepared.units, prepared.inputs["source_commands_sha256"]),
            "native compiler commands changed during build")
    config = native_config(plan)
    current = configuration_inputs(prepared.directory, stage / "native-project", tools["sdk"],
                                   config["framework"] == "esp-idf", tools.get("zephyr_modules"))
    if "zephyr_board" in tools:
        zephyr.check_board(plan, prepared.directory, tools)
    if config["framework"] == "esp-idf":
        components.check_project(plan, stage)
    configured = prepared.inputs.keys() - {"source_units", "source_commands_sha256", "source_date_epoch"}
    require(configured == current.keys(), f"native configuration inventory changed: {sorted(configured ^ current.keys())}")
    for name, digest in current.items():
        require(digest == prepared.inputs[name], f"native {name} changed during build")
    roots = compiler_include_roots(tools, env)
    digests, _ = include_inputs(roots, tools["observed"])
    require(digests == tools["include_digests"], "native compiler header search or contents changed during build")
    runtime_digests, runtime_paths = compiler_runtime_inputs(config, tools, env)
    require((runtime_digests, runtime_paths) == (tools["runtime_digests"], tools["runtime_paths"]),
            "native compiler runtime search or contents changed during build")
    require(sdk_identity(tools["sdk"], config["sdk_commit"], env) == tools["sdk_record"],
            "native SDK identity changed during build")
    require(python_identity(tools["python"], env) == tools["python_record"],
            "native Python dependencies changed during build")
    tools["observed"].verify()


def build(plan, stage, prepared, tools, env):
    if "cube" in plan:
        return cube.build(plan, stage, prepared, tools, env)
    build_dir, native, units = prepared.directory, prepared.env, prepared.units
    subprocess.run([tools["cmake"], "--build", build_dir, "--parallel", "4"], env=native, check=True)
    audit_includes(plan, stage, tools, build_dir, units, native)
    check_symbol_dependencies(plan, object_symbols(tools["nm"], units, build_dir, native))
    image = stage / "image"
    image.mkdir()
    if native_config(plan)["framework"] == "esp-idf":
        check_elf(build_dir / "xplat_native.elf", tools["machine"])
        check_elf(build_dir / "bootloader/bootloader.elf", tools["machine"])
        firmware.idf_images(build_dir, image, python=tools["python"], env=native)
        map_file = build_dir / "xplat_native.map"
        bootloader = build_dir / "bootloader"
        audit_linker_inputs(bootloader / "bootloader.map", bootloader, stage, tools)
        shutil.copyfile(bootloader / "bootloader.elf", image / "bootloader.elf")
        copy_link_map(bootloader / "bootloader.map", image / "bootloader.map", stage, tools)
    else:
        if "zephyr_board" in tools:
            zephyr.board_images(build_dir, image, tools, native)
        else:
            shutil.copy2(build_dir / "zephyr/zephyr.exe", image / "app.elf")
        map_file = build_dir / "zephyr/zephyr.map"
    audit_linker_inputs(map_file, build_dir, stage, tools)
    copy_link_map(map_file, image / "link.map", stage, tools)
    return image


def inspect(plan, image, tools, env):
    if "cube" in plan:
        return cube.inspect(plan, image, tools, env)
    if "zephyr_board" in tools:
        return zephyr.inspect_board(plan, image, tools, env)
    elf = image / "app.elf"
    sections = list(allocated_elf_sections(tools["objdump"], elf, env))
    require(sections, "native ELF has no observable allocated sections")
    for section in sections:
        section["category"] = "loaded" if "LOAD" in section["flags"] else "zero-fill-or-reservation"
    report = {"sections": sections, "physical_bank_accounting": "unresolved: native SDK owns placement",
              "stack_reservation_bytes": None, "heap_reservation_bytes": None,
              "stack_peak_bytes": None, "heap_peak_bytes": None}
    if native_config(plan)["framework"] == "esp-idf":
        return firmware.inspect(plan, image, tools, env, report)
    return {**report, "executable_bytes": elf.stat().st_size, "scope": "Zephyr native-sim process"}
