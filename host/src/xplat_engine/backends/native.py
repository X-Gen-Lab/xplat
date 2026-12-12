"""Delegate a closed source selection to ESP-IDF or Zephyr's native CMake project."""
from dataclasses import dataclass
import json
from importlib import metadata
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys
import tempfile

from xplat_engine.backends.inputs import check_symbol_dependencies, compiler_inputs
from xplat_engine.plugins.identity import distribution_identity
from xplat_engine.infrastructure.tool_inputs import ToolFiles
from xplat_engine.infrastructure.toolchain import (
    allocated_elf_sections,
    object_symbols,
    run_text,
    system_includes,
)
from xplat_engine.infrastructure.toolchain import build_env
from xplat_engine.infrastructure.files import encoded, file_hash, require, sha
from xplat_engine.model.manifest import fields


RUNTIME_FILES = ("crt0.o", "crt1.o", "Scrt1.o", "crti.o", "crtn.o", "crtbegin.o", "crtbeginS.o", "crtend.o",
                 "crtendS.o", "libgcc.a", "libgcc_eh.a", "libgcc_s.so", "libstdc++.a", "libstdc++.so",
                 "libc.a", "libc.so", "libc_nonshared.a", "libm.a", "libm.so", "libnosys.a")


@dataclass(frozen=True)
class NativeBuild:
    directory: Path
    env: dict
    units: dict
    inputs: dict


def cmake_string(text):
    require(";" not in text and "]=]" not in text, f"unsupported CMake path: {text!r}")
    return "[=[" + text + "]=]"


def sdk_identity(sdk, commit, env=None):
    if env is None:
        env = build_env()

    def git(*args):
        return run_text(["git", "-C", sdk, *args], env)
    head = git("rev-parse", "HEAD")
    require(head == commit, f"native SDK commit {head} differs from declared {commit}")
    require(not git("status", "--porcelain", "--untracked-files=normal", "--ignore-submodules=none"),
            f"dirty native SDK {sdk}")
    # Gitlinks in the parent tree declare every nested revision. Uninitialised
    # submodules outside the configured subset are harmless and recorded.
    refs = git("submodule", "status", "--recursive")
    require(not any(line.startswith(("+", "U")) for line in refs.splitlines()), "native SDK gitlink mismatch")
    return {"commit": head, "gitlinks": sorted(line.lstrip().split(" (", 1)[0] for line in refs.splitlines())}


def native_config(plan):
    config = plan["build"]["config"]
    fields(config, {"framework", "sdk_commit", "board", "requires"}, "native backend config")
    require(config["framework"] in ("esp-idf", "zephyr"), "native framework must be esp-idf or zephyr")
    require(isinstance(config["sdk_commit"], str) and re.fullmatch(r"[a-f0-9]{40}", config["sdk_commit"]),
            "native SDK needs a full Git commit")
    board = config["board"]
    require(isinstance(board, str) and re.fullmatch(r"[a-z][a-z0-9_]*(?:/[a-z0-9_]+)*", board), "invalid native board")
    requires = config["requires"]
    require(isinstance(requires, list) and all(isinstance(s, str) and re.fullmatch(r"[A-Za-z][A-Za-z0-9_]+", s)
            for s in requires) and len(set(requires)) == len(requires), "invalid native component requirements")
    require(config["framework"] == "esp-idf" or not requires, "declare Zephyr features in the Kconfig input")
    require(set(plan["build"]["files"]) <= {"kconfig"}, "unsupported native file role")
    return config


def cmake_program(frontend, env):
    # Python-installed CMake has a location-specific shebang in the launcher.
    # Ask CMake for its own executable, then fingerprint and invoke that file.
    with tempfile.TemporaryDirectory() as work:
        script = Path(work) / "identity.cmake"
        script.write_text('file(WRITE "${CMAKE_SCRIPT_MODE_FILE}.path" "${CMAKE_COMMAND}")\n')
        subprocess.run([frontend, "-P", script], env=env, check=True)
        binary = Path(script.with_suffix(".cmake.path").read_text())
        require(binary.is_absolute() and binary.is_file() and os.access(binary, os.X_OK),
                "CMake failed to identify its executable")
        return binary.resolve()


def compiler_programs(tools, env):
    """Identify the actual GNU drivers and subprocesses behind the SDK launchers."""
    programs = {}
    for role in ("cc", "cxx"):
        invocation = subprocess.check_output([tools[role], "-###", "-c", "-x", "c", os.devnull],
                                             stderr=subprocess.STDOUT, text=True, env=env)
        match = re.search(r"^COLLECT_GCC=(.+)$", invocation, re.MULTILINE)
        require(match, f"cannot identify the GNU driver for {role}")
        programs[role + "_driver"] = match[1]
        if role == "cc":
            # Board launchers can select an ISA description loaded by the underlying compiler.
            config = re.search(r"'-mdynconfig=([A-Za-z0-9_.-]+)'", invocation)
            if config:
                programs["xtensa_configuration"] = str(Path(match[1]).resolve().parent.parent / "lib" / config[1])
    for role in ("cc1", "cc1plus", "as", "collect2", "ld", "ar", "ranlib", "nm", "objcopy", "objdump"):
        compiler = tools["cxx"] if role == "cc1plus" else tools["cc"]
        programs[role] = subprocess.check_output([compiler, "-print-prog-name=" + role],
                                                 text=True, env=env).strip()
    resolved = {}
    for role, name in programs.items():
        binary = shutil.which(name, mode=os.F_OK if role == "xtensa_configuration" else os.X_OK, path=env["PATH"])
        require(binary, f"missing native compiler program {role}: {name}")
        resolved[role] = Path(binary).resolve()
    return resolved


def python_identity(python, env):
    # Inspect the interpreter that CMake invokes; the CLI can live in a different environment.
    script = ("import json,sys,sysconfig; print(json.dumps([sys.path, "
              "sysconfig.get_config_var('LIBDIR'), sysconfig.get_config_var('LDLIBRARY')]))")
    paths, libdir, library = json.loads(subprocess.check_output([python, "-I", "-c", script], env=env))
    packages = sorted((distribution_identity(dist) for dist in metadata.distributions(path=paths)),
                      key=lambda item: (item["distribution"], item["version"], item["sha256"]))
    record = {"python_packages_sha256": sha(encoded([(pkg["distribution"], pkg["version"]) for pkg in packages])),
              "python_distributions": packages}
    if libdir and library and (Path(libdir) / library).is_file():
        record["python_library_sha256"] = file_hash(Path(libdir) / library)
    return record


def include_inputs(roots, observed):
    """Lock search order, names and bytes, including optional headers and symlinks."""
    files = set()
    inventory = []

    def visit(root, folder, parents, members):
        real = folder.resolve()
        require(real not in parents, f"cyclic native compiler include directory: {folder}")
        for path in sorted(folder.iterdir()):
            if path.is_dir():
                visit(root, path, parents | {real}, members)
            elif path.is_file():
                resolved = path.resolve()
                files.add(resolved)
                members[path.relative_to(root).as_posix()] = observed.digest(resolved)

    for root in roots:
        members = {}
        visit(root, root, set(), members)
        inventory.append(sha(encoded(members)))
    return inventory, files


def compiler_include_roots(tools, env):
    roots = system_includes(tools["cc"], [], env)
    roots.extend(system_includes(tools["cxx"], [], env, language="c++"))
    sysroot = run_text([tools["cc"], "-print-sysroot"], env)
    if sysroot:
        roots.extend(path for base in ("include", "sys-include", "usr/include")
                     if (path := Path(sysroot) / base).is_dir())
    return list(dict.fromkeys(roots))


def compiler_runtime_inputs(config, tools, env):
    """Resolve runtime objects in the compiler's supported native multilib modes."""
    modes = {"default": ()}
    if config["framework"] == "esp-idf":
        modes["no-rtti"] = ("-fno-rtti",)
    records, paths = {}, set()
    for mode, flags in modes.items():
        for name in RUNTIME_FILES:
            candidate = Path(run_text([tools["cc"], *flags, "-print-file-name=" + name], env))
            if candidate.is_absolute() and candidate.is_file():
                paths.add(candidate.resolve())
                records[f"{mode}/{name}"] = tools["observed"].digest(candidate)
        require(f"{mode}/libgcc.a" in records, f"native compiler did not resolve libgcc.a for {mode}")
    return records, paths


def probe(plan, env):
    config = native_config(plan)
    idf = config["framework"] == "esp-idf"
    var = "IDF_PATH" if idf else "ZEPHYR_BASE"
    require(os.environ.get(var), f"{var} must point to the pinned native SDK")
    sdk = Path(os.environ[var]).resolve()
    record = {"sdk": sdk_identity(sdk, config["sdk_commit"], env)}
    prefix = "xtensa-" + config["board"] + "-elf-" if idf else ""
    names = {"cmake": "cmake", "ninja": "ninja", "python": os.getenv("XPLAT_NATIVE_PYTHON", sys.executable),
             "cc": prefix + "gcc", "cxx": prefix + "g++", "ld": prefix + "ld" if idf else "ld.bfd",
             "git": "git"}
    if not idf:
        names["make"] = "make"  # Zephyr builds its native simulator runner with Make.
    observed = ToolFiles(env)
    tools = {"sdk": sdk, "sdk_record": record["sdk"], "observed": observed}
    for role, name in names.items():
        binary = shutil.which(name, path=env["PATH"])
        require(binary, f"missing native {role}: {name}")
        # Keep the interpreter's venv symlink when invoking it.
        tools[role] = cmake_program(binary, env) if role == "cmake" else Path(binary).absolute()
        record[role] = dict(observed.program(tools[role]), version=run_text([tools[role], "--version"], env).splitlines()[0])
    programs = compiler_programs(tools, env)
    tools.update(nm=programs["nm"], objdump=programs["objdump"])
    compiler_ids = {role: observed.program(path) for role, path in programs.items()}
    record["compiler_programs"] = {role: info["sha256"] for role, info in compiler_ids.items()}
    record["compiler_runtime"] = {role: info["runtime"] for role, info in compiler_ids.items()}
    include_roots = compiler_include_roots(tools, env)
    include_digests, tools["system_headers"] = include_inputs(include_roots, observed)
    tools["include_digests"] = record["compiler_include_dirs"] = include_digests
    runtime_digests, tools["runtime_paths"] = compiler_runtime_inputs(config, tools, env)
    tools["runtime_digests"] = record["compiler_runtime_files"] = runtime_digests
    tools["python_record"] = python_identity(tools["python"], env)
    record.update(tools["python_record"])
    return tools, record


def native_env(config, stage, tools, env):
    result = dict(env, HOME=str(stage / "home"), PYTHONDONTWRITEBYTECODE="1",
                  PYTHONPYCACHEPREFIX=str(stage / "pycache"))
    (stage / "home").mkdir(exist_ok=True)
    if config["framework"] == "esp-idf":
        result.update(IDF_PATH=str(tools["sdk"]), IDF_COMPONENT_MANAGER="0", IDF_TARGET=config["board"],
                      IDF_PYTHON_ENV_PATH=str(tools["python"].parent.parent))
        if "IDF_TOOLS_PATH" in os.environ:
            result["IDF_TOOLS_PATH"] = os.environ["IDF_TOOLS_PATH"]
    else:
        result.update(ZEPHYR_BASE=str(tools["sdk"]), ZEPHYR_TOOLCHAIN_VARIANT="host")
    return result


def project_units(stage, build, sources, compiler=None, commands=None):
    rows = json.loads((build / "compile_commands.json").read_bytes())
    selected = set(sources)
    units = {}
    origins = {"platform", "project", "generated"} | {Path(key).parts[0] for key in sources}
    for row in rows:
        directory = Path(row["directory"])
        source = (directory / row["file"]).resolve()
        if not source.is_relative_to(stage) or source.relative_to(stage).parts[0] not in origins:
            continue
        key = source.relative_to(stage).as_posix()
        argv = row.get("arguments") or (shlex.split(row["command"]) if "command" in row else None)
        if compiler is not None:
            require(argv and Path(argv[0]).resolve() == compiler.resolve(),
                    f"native SDK selected an undeclared compiler for {key}")
        if commands is not None:
            require(argv, f"missing native compiler arguments for {key}")
            commands[key] = [str(directory), *argv]
        if row.get("output"):
            obj = row["output"]
        else:
            obj = argv[argv.index("-o") + 1]
        require(key not in units.values(), f"native source closure compiles {key} twice")
        output = (directory / obj).resolve().relative_to(build).as_posix()
        require(output not in units, f"native object collision: {output}")
        units[output] = key
    found = set(units.values())
    require(found == selected,
            f"native source closure differs: missing={sorted(selected-found)}, extra={sorted(found-selected)}")
    return units


def normalize_paths(contents, stage, tools):
    roots = [(stage, b"/XPLAT"), (tools["sdk"], b"/XPLAT_SDK"),
             (tools["cc"].resolve().parent.parent, b"/XPLAT_TOOLCHAIN")]
    for root, label in sorted(roots, key=lambda entry: len(str(entry[0])), reverse=True):
        path = os.fsencode(root)
        contents = contents.replace(path + b"/", label + b"/").replace(path + b"=", label + b"=")
    return contents


def configured_units(plan, stage, tools, build_dir):
    commands = {}
    units = project_units(stage, build_dir, plan["sources"], tools["cc"], commands)
    return units, sha(normalize_paths(encoded(commands), stage, tools))


def cmake_inputs(build_dir, project, sdk):
    """Fingerprint the SDK and CMake installation files consumed by this specific configure."""
    reply = build_dir / ".cmake/api/v1/reply"
    index_file, = reply.glob("index-*.json")
    index = json.loads(index_file.read_bytes())
    description = index["reply"]["cmakeFiles-v1"]["jsonFile"]
    data = json.loads((reply / description).read_bytes())
    cmake_root = Path(index["cmake"]["paths"]["root"]).resolve()
    files = {}
    for item in data["inputs"]:
        source = (project / item["path"]).resolve()
        if source.is_relative_to(project.parent):
            continue  # The engine creates this directory from frozen inputs for this invocation.
        if source.is_relative_to(sdk):
            relative = source.relative_to(sdk)
            if ".git" in relative.parts:
                continue  # sdk_identity binds commits and submodules independently of checkout layout.
            key = "sdk/" + relative.as_posix()
        elif source.is_relative_to(cmake_root):
            key = "cmake/" + source.relative_to(cmake_root).as_posix()
        else:
            raise ValueError(f"undeclared native CMake input: {source}")
        if key not in files:
            files[key] = file_hash(source)
    require(files, "CMake did not report its configuration dependencies")
    return sha(encoded(files))


def kconfig_values(fragment):
    values = {}
    for raw in fragment.read_text(encoding="utf-8-sig").splitlines():
        line = raw.strip()
        disabled = re.fullmatch(r"# (CONFIG_\w+) is not set", line)
        if disabled:
            values[disabled[1]] = "n"
        elif line and not line.startswith("#"):
            match = re.fullmatch(r"(CONFIG_\w+)=(.*)", line)
            require(match, f"invalid native Kconfig assignment in {fragment.name}: {line}")
            value = match[2].strip()
            if re.fullmatch(r"[+-]?[0-9]+", value):
                value = int(value, 10)
            elif re.fullmatch(r"0[xX][0-9a-fA-F]+", value):
                value = int(value, 16)
            values[match[1]] = value
    return values


def check_kconfig(fragment, effective):
    selected = kconfig_values(effective)
    for name, value in kconfig_values(fragment).items():
        actual = selected.get(name, "n")  # Kconfig omits symbols with disabled dependencies.
        require(value == actual, f"native Kconfig {name}: requested {value!r}, effective {actual!r}")


def configuration_inputs(build_dir, project, sdk, idf):
    config_file = project / "sdkconfig" if idf else build_dir / "zephyr/.config"
    inputs = {"configuration": file_hash(config_file),
              "cmake_inputs_sha256": cmake_inputs(build_dir, project, sdk)}
    if idf:
        # IDF embeds its Git description and the selected application version.
        manifest = json.loads((build_dir / "project_description.json").read_bytes())
        inputs.update(sdk_version=manifest["git_revision"], application_version=manifest["project_version"])
    return inputs


def prepare(plan, stage, tools, env):
    config = native_config(plan)
    idf = config["framework"] == "esp-idf"
    project = stage / "native-project"
    build_dir = stage / "native-build"
    project.mkdir()
    native = native_env(config, stage, tools, env)
    source_dir = project / "main" if idf else project
    source_dir.mkdir(exist_ok=True)
    source_list = " ".join(cmake_string(os.path.relpath(stage / key, source_dir)) for key in plan["sources"])
    include_list = " ".join(cmake_string(os.path.relpath(stage / key, source_dir)) for key in plan["include_dirs"])
    args = [tools["cmake"], "-S", project, "-B", build_dir, "-GNinja", "-DCMAKE_EXPORT_COMPILE_COMMANDS=ON",
            "-DCMAKE_MAKE_PROGRAM=" + str(tools["ninja"])]
    conf = plan["build"]["files"].get("kconfig")
    stage_map = cmake_string(f"-ffile-prefix-map={stage}=/XPLAT")
    if idf:
        top = ('set(COMPONENTS main)\ninclude("$ENV{IDF_PATH}/tools/cmake/project.cmake")\nproject(xplat_native)\n')
        args.extend(["-DCCACHE_ENABLE=0", "-DIDF_TARGET=" + config["board"], "-DPYTHON=" + str(tools["python"]),
                     "-DPROJECT_VER=" + plan["packages"][plan["application"]]["version"]])
        if conf:
            args.append("-DSDKCONFIG_DEFAULTS=" + str(stage / conf))
        requires = " ".join(config["requires"])
        (source_dir / "CMakeLists.txt").write_text(
            f"idf_component_register(SRCS {source_list} INCLUDE_DIRS {include_list} PRIV_REQUIRES {requires})\n"
            f"target_compile_options(${{COMPONENT_LIB}} PRIVATE {stage_map})\n")
    else:
        # The simulator's final process is built by a separate Make invocation.
        # Apply the prefix mapping to both Zephyr's kernel and its native runner.
        sdk_map = cmake_string("-ffile-prefix-map=" + str(tools["sdk"]) + "=/ZEPHYR")
        prefix_maps = f"{stage_map} {sdk_map}"
        top = ('find_package(Zephyr REQUIRED HINTS "$ENV{ZEPHYR_BASE}")\nproject(xplat_native)\n'
               f'zephyr_compile_options({prefix_maps})\n'
               f'target_compile_options(native_simulator INTERFACE {prefix_maps})\n'
               f'target_sources(app PRIVATE {source_list})\ntarget_include_directories(app PRIVATE {include_list})\n')
        args.extend(["-DBOARD=" + config["board"], "-DPython3_EXECUTABLE=" + str(tools["python"]),
                     "-DBUILD_VERSION=" + config["sdk_commit"][:12], "-DUSER_CACHE_DIR=" + str(stage / "zephyr-cache"),
                     "-DZEPHYR_MODULES=", "-DZEPHYR_EXTRA_MODULES="])
        (project / "prj.conf").write_bytes((stage / conf).read_bytes() if conf else b"")
    (project / "CMakeLists.txt").write_text("cmake_minimum_required(VERSION 3.20)\n" + top)
    query = build_dir / ".cmake/api/v1/query"
    query.mkdir(parents=True)
    (query / "cmakeFiles-v1").touch()
    subprocess.run(args, check=True, env=native)
    units, commands = configured_units(plan, stage, tools, build_dir)
    if conf:
        config_file = project / "sdkconfig" if idf else build_dir / "zephyr/.config"
        check_kconfig(stage / conf, config_file)
    inputs = configuration_inputs(build_dir, project, tools["sdk"], idf)
    inputs.update(source_units=sorted(units.values()), source_commands_sha256=commands)
    return NativeBuild(build_dir, native, units, inputs), inputs


def audit_includes(plan, stage, tools, build_dir, units, env):
    # Ninja records dependencies from the actual compiler invocations. The SDK
    # owns native-generated sources. Component headers must be in the frozen IR.
    allowed = compiler_inputs(plan, stage)
    for obj, source in units.items():
        deps = subprocess.check_output([tools["ninja"], "-C", build_dir, "-t", "deps", obj], text=True, env=env)
        require("#deps" in deps and "deps not found" not in deps, f"missing native compiler dependencies for {source}")
        for line in deps.splitlines():
            if line.startswith("    "):
                path = (build_dir / line.strip()).resolve()
                require(path in allowed[source] or path in tools["system_headers"] or
                        path.is_relative_to(tools["sdk"]) or path.is_relative_to(build_dir),
                        f"undeclared native compiler input: {path} for {source}; check module dependencies")


def verify_inputs(plan, stage, prepared, tools, env):
    require(configured_units(plan, stage, tools, prepared.directory) ==
            (prepared.units, prepared.inputs["source_commands_sha256"]),
            "native compiler commands changed during build")
    config = native_config(plan)
    current = configuration_inputs(prepared.directory, stage / "native-project", tools["sdk"],
                                   config["framework"] == "esp-idf")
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


def copy_link_map(source, destination, stage, tools):
    destination.write_bytes(normalize_paths(source.read_bytes(), stage, tools))


def audit_linker_inputs(map_file, directory, stage, tools):
    inputs = [(directory / line.removeprefix("LOAD ")).resolve() for line in map_file.read_text().splitlines()
              if line.startswith("LOAD ")]
    require(inputs, f"no native linker input records in {map_file.name}")
    for path in inputs:
        require(path.is_file() and (path.is_relative_to(stage) or path.is_relative_to(tools["sdk"]) or
                                   path in tools["runtime_paths"]),
                f"undeclared native linker input: {path}")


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


def build(plan, stage, prepared, tools, env):
    build_dir, native, units = prepared.directory, prepared.env, prepared.units
    subprocess.run([tools["cmake"], "--build", build_dir, "--parallel", "4"], env=native, check=True)
    audit_includes(plan, stage, tools, build_dir, units, native)
    check_symbol_dependencies(plan, object_symbols(tools["nm"], units, build_dir, native))
    image = stage / "image"
    image.mkdir()
    if native_config(plan)["framework"] == "esp-idf":
        idf_images(build_dir, image)
        map_file = build_dir / "xplat_native.map"
        bootloader = build_dir / "bootloader"
        audit_linker_inputs(bootloader / "bootloader.map", bootloader, stage, tools)
    else:
        shutil.copy2(build_dir / "zephyr/zephyr.exe", image / "app.elf")
        map_file = build_dir / "zephyr/zephyr.map"
    audit_linker_inputs(map_file, build_dir, stage, tools)
    copy_link_map(map_file, image / "link.map", stage, tools)
    return image


def inspect(plan, image, tools, env):
    elf = image / "app.elf"
    sections = list(allocated_elf_sections(tools["objdump"], elf, env))
    require(sections, "native ELF has no observable allocated sections")
    for section in sections:
        section["category"] = "loaded" if "LOAD" in section["flags"] else "zero-fill-or-reservation"
    report = {"sections": sections, "physical_bank_accounting": "unresolved: native SDK owns placement",
              "stack_reservation_bytes": None, "heap_reservation_bytes": None,
              "stack_peak_bytes": None, "heap_peak_bytes": None}
    if native_config(plan)["framework"] == "esp-idf":
        return {**report, "application_bytes": (image / "app.bin").stat().st_size, "scope": "ESP-IDF application binary"}
    return {**report, "executable_bytes": elf.stat().st_size, "scope": "Zephyr native-sim process"}
