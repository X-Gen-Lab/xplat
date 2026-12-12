"""Resolve CMake, GNU drivers, runtime files and include search roots."""
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

from xplat_engine.backends.native.configuration import native_config
from xplat_engine.backends.native.environment import python_identity, sdk_identity
from xplat_engine.backends.native.esp_idf import target_toolchain, validate_compilers
from xplat_engine.infrastructure.files import encoded, require, sha
from xplat_engine.infrastructure.tool_inputs import ToolFiles
from xplat_engine.infrastructure.toolchain import run_text, system_includes
from xplat_engine.model.native_sdk import RELEASES, activate, installation_for, release_name, source_identity


RUNTIME_FILES = ("crt0.o", "crt1.o", "Scrt1.o", "crti.o", "crtn.o", "crtbegin.o", "crtbeginS.o", "crtend.o",
                 "crtendS.o", "libgcc.a", "libgcc_eh.a", "libgcc_s.so", "libstdc++.a", "libstdc++.so",
                 "libc.a", "libc.so", "libc_nonshared.a", "libm.a", "libm.so", "libnosys.a")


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


def include_inputs(roots, observed):
    """Lock search order, names and bytes, including optional headers and symlinks."""
    files = set()
    inventory = []

    def visit(folder, parents, prefix, members):
        require(folder not in parents, f"cyclic native compiler include directory: {folder}")
        with os.scandir(folder) as entries:
            for entry in entries:
                key = prefix + entry.name
                # The parent is already canonical. Resolve links individually while keeping the
                # compiler-visible spelling in the sorted inventory, including directory aliases.
                path = Path(entry.path)
                if entry.is_symlink():
                    path = path.resolve()
                if entry.is_dir():
                    visit(path, parents | {folder}, key + "/", members)
                elif entry.is_file():
                    files.add(path)
                    members[key] = observed.digest_resolved(path)

    for root in roots:
        members = {}
        visit(root.resolve(), set(), "", members)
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
    files = RUNTIME_FILES
    if "zephyr_board" in tools:
        modes["board"] = ("-mcpu=" + tools["zephyr_board"]["cpu"], "-mthumb", "-mfloat-abi=soft")
    if config["framework"] == "esp-idf":
        # newlib/project_include.cmake transforms nano.specs for CONFIG_LIBC_NEWLIB_NANO_FORMAT
        # (the default for ESP32-C2). The specs redirect -lc, -lg and -lm for each multilib.
        files += ("nano.specs", "libc_nano.a", "libg_nano.a", "libm_nano.a")
        modes["no-rtti"] = ("-fno-rtti",)
        # IDF chooses the final ISA and ABI in its generated response files.
        # Resolve the driver's supported runtime variants before configuration.
        for line in run_text([tools["cc"], "-print-multi-lib"], env).splitlines():
            path, _, options = line.partition(";")
            if path in {".", "no-rtti"}:
                continue
            flags = tuple("-" + value for value in options.split("@") if value)
            if tools["machine"] == "xtensa-esp-elf":
                if path.split("/")[0] != config["board"]:
                    continue
                flags = tuple(flag for flag in flags if not flag.startswith("-mdynconfig="))
            if flags and flags not in modes.values():
                modes[path] = flags
    records, paths = {}, set()
    for mode, flags in modes.items():
        for name in files:
            candidate = Path(run_text([tools["cc"], *flags, "-print-file-name=" + name], env))
            if candidate.is_absolute() and candidate.is_file():
                paths.add(candidate.resolve())
                records[f"{mode}/{name}"] = tools["observed"].digest(candidate)
        require(f"{mode}/libgcc.a" in records, f"native compiler did not resolve libgcc.a for {mode}")
    return records, paths


def probe(plan, env):
    config = native_config(plan)
    idf = config["framework"] == "esp-idf"
    selected = installation_for(config)
    if selected is not None:
        name = release_name(config)
        root = Path(selected["root"])
        sdk, python = activate(root, name, env)
        tools, record = probe_runtime(plan, env, sdk, python, root / "tools")
        expected = selected["identity"].get("toolchains", {}).get(config["board"])
        require(sha(encoded(record)) == expected, f"{name}: installed SDK or toolchain differs from its registration")
        record["installation_sha256"] = selected["sha256"]
        return tools, record
    if not idf:
        module_sdk = RELEASES.get(release_name(config), {})
        require(not module_sdk.get("components"), "Zephyr board requires a registered SDK with pinned modules")
    var = "IDF_PATH" if idf else "ZEPHYR_BASE"
    require(os.environ.get(var), f"{var} must point to the pinned native SDK")
    sdk = Path(os.environ[var]).resolve()
    python = os.environ.get("XPLAT_NATIVE_PYTHON", sys.executable)
    idf_tools = Path(os.environ.get("IDF_TOOLS_PATH", Path.home() / ".espressif")).resolve()
    return probe_runtime(plan, env, sdk, python, idf_tools)


def probe_runtime(plan, env, sdk, python, idf_tools, *, observed=None):
    config = plan["build"]["config"]
    idf = config["framework"] == "esp-idf"
    record = {"sdk": sdk_identity(sdk, config["sdk_commit"], env)}
    prefix = ""
    module_root = None
    if not idf:
        name = release_name(config)
        release = RELEASES.get(name, {})
        if release.get("components"):
            module_root = sdk.parent / "modules"
            record["zephyr_modules"] = source_identity(name, release, module_root)
            prefix = release["boards"][config["board"]]["triple"] + "-"
    if idf:
        selection = target_toolchain(sdk, config["board"])
        prefix = selection["prefix"]
        record["sdk_toolchain"] = selection
    names = {"cmake": "cmake", "ninja": "ninja", "python": str(python),
             "cc": prefix + "gcc", "cxx": prefix + "g++", "ld": prefix + "ld" if prefix else "ld.bfd",
             "git": "git"}
    if module_root:
        names["dtc"] = "dtc"
    elif not idf:
        names["make"] = "make"  # Zephyr builds its native simulator runner with Make.
    if observed is None:
        observed = ToolFiles(env)
    tools = {"sdk": sdk, "sdk_record": record["sdk"], "observed": observed}
    if idf:
        tools["idf_tools_path"] = idf_tools
        roms = idf_tools.parent / "esp-rom-elfs"
        if roms.is_dir():
            record["rom_elfs"] = {entry.name: observed.digest(entry) for entry in sorted(roms.glob("*.elf"))}
            require(record["rom_elfs"], "empty ESP ROM ELF directory")
            tools["rom_elfs"] = roms
        release = RELEASES.get(release_name(config))
        if release:
            constraint = idf_tools / release["constraints"]
            require(constraint.is_file(), f"missing offline ESP-IDF constraints {constraint}")
            record["constraints_sha256"] = observed.digest(constraint)
            require(record["constraints_sha256"] == release["constraints_sha256"],
                    f"ESP-IDF Python constraint file changed: {constraint}")
    for role, name in names.items():
        binary = shutil.which(name, path=env["PATH"])
        require(binary, f"missing native {role}: {name}")
        # Keep the interpreter's venv symlink when invoking it.
        tools[role] = cmake_program(binary, env) if role == "cmake" else Path(binary).absolute()
        record[role] = dict(observed.program(tools[role]), version=run_text([tools[role], "--version"], env).splitlines()[0])
    if module_root:
        board = release["boards"][config["board"]]
        for compiler in ("cc", "cxx"):
            require(run_text([tools[compiler], "-dumpmachine"], env) == board["triple"],
                    f"Zephyr {compiler} compiler triple differs from {board['triple']}")
        tools.update(zephyr_modules=module_root, zephyr_board=board, machine=board["triple"])
    if idf:
        validate_compilers(plan, selection, tools, env)
        tools["machine"] = selection["machine"]
    programs = compiler_programs(tools, env)
    tools.update(nm=programs["nm"], objdump=programs["objdump"], objcopy=programs["objcopy"])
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
