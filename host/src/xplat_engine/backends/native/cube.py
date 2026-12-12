"""Run a project-owned Cube CMake build, exporting only the resolved portable components."""
import json
from pathlib import Path
import re
import shutil
import struct
import subprocess

from xplat_engine.backends import gnu
from xplat_engine.backends.inputs import check_symbol_dependencies, compiler_inputs
from xplat_engine.backends.native.contract import NativeBuild
from xplat_engine.backends.native.input_audit import cmake_inputs, copy_link_map, normalize_paths, project_units
from xplat_engine.backends.native.toolchain import cmake_program, include_inputs
from xplat_engine.infrastructure.files import encoded, file_hash, require, sha
from xplat_engine.infrastructure.toolchain import object_symbols, system_includes
from xplat_engine.model.native_sdk import source_sdk


def _flags(plan):
    abi = plan["abi"]
    flags = ["-mcpu=" + abi["cpu"], "-mthumb"]
    if abi.get("fpu"):
        flags += ["-mfpu=" + abi["fpu_type"], "-mfloat-abi=hard"]
    return flags


def component_file(plan):
    # The native owner supplies its own chip defines, SDK includes, startup and layout.
    lines = ["cmake_minimum_required(VERSION 3.20)", "add_library(xplat_components STATIC"]
    lines += ["    tree/" + key for key in plan["sources"]]
    lines.append(")")
    if plan["include_dirs"]:
        lines.append("target_include_directories(xplat_components PUBLIC")
        lines += ["    tree/" + key for key in plan["include_dirs"]]
        lines.append(")")
    lines.append("target_compile_features(xplat_components PRIVATE c_std_99)")
    lines.append("target_compile_options(xplat_components PRIVATE " + " ".join(_flags(plan)) +
                 " -Os -ffunction-sections -fdata-sections)")
    return "\n".join(lines) + "\n"


def _gnu_view(plan):
    config = dict(tools={key: "arm-none-eabi-" + key for key in ("gcc", "objdump", "objcopy")},
                  triple="arm-none-eabi", abi=_flags(plan), cflags=[], ldflags=["-nostdlib"], libs=["c", "gcc"],
                  runtime_files=["libc.a", "libgcc.a"], memory_regions=plan["cube"]["memory_regions"],
                  outputs={"app.bin": ["-O", "binary"], "app.hex": ["-O", "ihex"]})
    return dict(plan, build=dict(plan["build"], config=config))


def _sdk(plan):
    directory, identity = source_sdk(plan["build"]["config"]["sdk"])
    require(identity == plan["cube"]["sdk"], "native Cube SDK installation drift")
    return directory


def probe(plan, env):
    sdk = _sdk(plan)
    tools, record = gnu.probe(_gnu_view(plan), env)
    tools.update(cc=tools["gcc"], sdk=sdk)
    record["cube_sdk"] = plan["cube"]["sdk"]["sha256"]
    for role in ("cmake", "ninja"):
        path = shutil.which(role, path=env["PATH"])
        require(path, f"missing native Cube tool: {role}")
        tools[role] = cmake_program(path, env) if role == "cmake" else Path(path).resolve()
        record[role] = tools["observed"].program(tools[role])
    roots = system_includes(tools["cc"], _flags(plan), env)
    record["compiler_headers"], tools["system_headers"] = include_inputs(roots, tools["observed"])
    tools["include_digests"] = record["compiler_headers"]
    return tools, record


def _units(plan, stage, build_dir, tools):
    module_keys = ["native-export/tree/" + name for name in plan["sources"]]
    commands = {}
    units = project_units(stage, build_dir, [*module_keys, *plan["cube"]["sources"]], tools["cc"], commands)
    vendor = project_units(tools["sdk"], build_dir, plan["cube"]["sdk_sources"], tools["cc"], commands)
    rows = json.loads((build_dir / "compile_commands.json").read_bytes())
    require(len(rows) == len(commands) == len(set(units) | set(vendor)), "unexpected native Cube translation unit")
    for key, invocation in commands.items():
        required = set(_flags(plan))
        if key not in module_keys:
            required.add("-D" + plan["abi"]["cmsis_device"])
        conflicting = [flag for flag in invocation if flag.startswith(
            ("-mcpu=", "-march=", "-mfpu=", "-mfloat-abi=", "-marm", "-DSTM32", "-USTM32", "@"))
                       and flag not in required]
        require(required <= set(invocation) and not conflicting, f"Cube CPU, part or floating-point ABI differs: {key}")
    return {**units, **vendor}, normalize_paths(encoded(commands), stage, tools)


def _inputs(plan, stage, tools, directory):
    units, commands = _units(plan, stage, directory, tools)
    files = cmake_inputs(directory, stage / "project", tools["sdk"])
    return units, dict(cmake_inputs_sha256=files, source_commands_sha256=sha(commands),
                       source_units=sorted(units.values()))


def prepare(plan, stage, tools, env):
    export = stage / "native-export"
    for key in [*plan["sources"], *plan["headers"]]:
        dest = export / "tree" / key
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(stage / key, dest)
    (export / "CMakeLists.txt").write_text(component_file(plan))
    directory = stage / "native-build"
    query = directory / ".cmake/api/v1/query"
    query.mkdir(parents=True)
    (query / "cmakeFiles-v1").touch()
    args = [tools["cmake"], "-S", stage / "project", "-B", directory, "-GNinja",
            "-DCMAKE_EXPORT_COMPILE_COMMANDS=ON", "-DCMAKE_MAKE_PROGRAM=" + str(tools["ninja"]),
            "-DCMAKE_SYSTEM_NAME=Generic", "-DCMAKE_TRY_COMPILE_TARGET_TYPE=STATIC_LIBRARY",
            "-DCMAKE_C_COMPILER=" + str(tools["cc"]), "-DCMAKE_ASM_COMPILER=" + str(tools["cc"]),
            "-DXPLAT_EXPORT=" + str(export), "-DSTM32CUBE_ROOT=" + str(tools["sdk"])]
    subprocess.run(args, env=env, check=True)
    units, inputs = _inputs(plan, stage, tools, directory)
    return NativeBuild(directory, env, units, inputs), inputs


def verify_inputs(plan, stage, prepared, tools, env):
    require(_inputs(plan, stage, tools, prepared.directory) == (prepared.units, prepared.inputs),
            "Cube compiler commands or native CMake inputs changed during build")
    require(_sdk(plan) == tools["sdk"], "Cube SDK moved during build")
    export = stage / "native-export"
    require((export / "CMakeLists.txt").read_text() == component_file(plan), "Cube component registration changed")
    for key in [*plan["sources"], *plan["headers"]]:
        require(file_hash(export / "tree" / key) == plan["inputs"][key], f"Cube component changed: {key}")
    roots = system_includes(tools["cc"], _flags(plan), env)
    digests, _ = include_inputs(roots, tools["observed"])
    require(digests == tools["include_digests"], "Cube compiler header inputs changed during build")
    tools["observed"].verify()


def _check_objects(plan, stage, prepared, tools):
    directory = prepared.directory
    tree = stage / "native-export/tree"
    modules = compiler_inputs(plan, tree)
    owner = set(stage / key for key in plan["build"]["files"].values()) | {tree / key for key in plan["headers"]}
    components = {}
    direct = set()
    headers = set()
    for obj, input_key in prepared.units.items():
        key = input_key.removeprefix("native-export/tree/")
        if key in modules:
            components[obj] = key
        else:
            direct.add(obj)
        if not key.endswith(".c"):
            continue
        deps = subprocess.check_output([tools["ninja"], "-C", directory, "-t", "deps", obj],
                                       env=prepared.env, text=True)
        require("#deps" in deps and "(VALID)" in deps, f"missing Cube compiler dependencies for {key}")
        for line in deps.splitlines():
            if line.startswith("    "):
                path = (directory / line.strip()).resolve()
                sdk_input = key not in modules and path.is_relative_to(tools["sdk"])
                require(path in modules.get(key, owner) or path in tools["system_headers"] or sdk_input,
                        f"undeclared Cube compiler input {path} for {key}")
                if sdk_input:
                    headers.add(path.name)
    require(plan["abi"]["cmsis_device"].lower() + ".h" in headers, "Cube compiler did not include the device header")
    symbols = list(object_symbols(tools["nm"], components, directory, prepared.env))
    check_symbol_dependencies(plan, symbols)
    defined = {symbol for _, symbol, kind in symbols if kind != "U"}
    for symbol in defined:
        require(not re.fullmatch(r"main|SystemInit|.*_Handler|HAL_.*|MX_.*|__libc_init_array", symbol),
                f"Cube runtime or driver also defined by portable component: {symbol}")
    required = set(plan["cube"]["symbols"])
    requested = {symbol for key, symbol, kind in object_symbols(tools["nm"], prepared.units, directory, prepared.env)
                 if key in plan["cube"]["sources"] and kind == "U"}
    require(required <= defined & requested, "Cube application does not reference its declared component symbols")
    records = (directory / "link.map").read_text().splitlines()
    loaded = [line[5:] for line in records if line.startswith("LOAD ")]
    archive = "xplat/libxplat_components.a"
    actual = [key for key in loaded if key != "linker stubs" and
              (directory / key).resolve() not in tools["linker_inputs"]]
    require(sorted(actual) == sorted(direct | {archive}), "Cube MAP does not match configured native linker inputs")
    require(any(archive + "(" in line for line in records), "no exported component object linked by Cube")


def build(plan, stage, prepared, tools, env):
    directory = prepared.directory
    subprocess.run([tools["cmake"], "--build", directory, "--parallel", "4"], env=env, check=True)
    _check_objects(plan, stage, prepared, tools)
    image = stage / "image"
    image.mkdir()
    shutil.copyfile(directory / "app.elf", image / "app.elf")
    for name, switches in _gnu_view(plan)["build"]["config"]["outputs"].items():
        subprocess.run([tools["objcopy"], *switches, "app.elf", name], cwd=image, env=env, check=True)
    copy_link_map(directory / "link.map", image / "link.map", stage, tools)
    commands = normalize_paths((directory / "compile_commands.json").read_bytes(), stage, tools)
    (image / "compile_commands.json").write_bytes(commands)
    return image


def inspect(plan, image, tools, env):
    report = gnu.inspect(_gnu_view(plan), image, tools, env)
    binary = (image / "app.bin").read_bytes()
    require(64 <= len(binary) == report.get("flash_bytes"), "Cube BIN extent differs from ELF")
    with (image / "app.elf").open("rb") as stream:
        header = stream.read(20)
    require(header[:6] == b"\x7fELF\x01\x01" and header[18:20] == b"\x28\x00", "Cube needs 32-bit ARM ELF")
    listing = subprocess.check_output([tools["nm"], "--defined-only", "app.elf"], cwd=image, env=env, text=True)
    symbols = {row[2]: int(row[0], 16) for row in map(str.split, listing.splitlines()) if len(row) == 3}
    require({"Reset_Handler", "main", "SystemInit", *plan["cube"]["symbols"]} <= symbols.keys(),
            "Cube ELF missing startup or selected component symbols")
    msp, reset = struct.unpack_from("<II", binary)
    memory = plan["hardware"]["memory"].values()
    require(msp % 8 == 0 and any(bank["usage"] == "sram" and bank["origin"] < msp <= bank["origin"] + bank["size"]
                                 for bank in memory), "Cube MSP is outside physical SRAM")
    vector = next((s for s in report["sections"] if s["name"] == ".isr_vector"), {})
    require(vector and vector["lma"] == vector["vma"] and vector["size"] >= 64 and "LOAD" in vector["flags"]
            and vector["lma"] == min(s["lma"] for s in report["sections"] if "LOAD" in s["flags"])
            and reset == (symbols["Reset_Handler"] | 1) and vector["lma"] < reset < vector["lma"] + len(binary)
            and any("CODE" in s["flags"] and s["vma"] <= (reset & ~1) < s["vma"] + s["size"]
                    for s in report["sections"]), "Cube vector table or reset address differs from ELF")
    return dict(report, scope="Cube project-owned firmware", initial_msp=msp, reset_vector=reset,
                vector_base=vector["lma"], consumed_symbols=plan["cube"]["symbols"])
