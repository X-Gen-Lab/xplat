"""Reconcile configured translation units, compiler evidence and linker inputs."""
import json
import os
from pathlib import Path
import shlex
import subprocess

from xplat_engine.backends.inputs import compiler_inputs
from xplat_engine.backends.native.esp_idf import validate_isa
from xplat_engine.infrastructure.files import encoded, file_hash, require, sha


def project_units(stage, build, sources, compiler=None, commands=None, cxx=None):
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
            expected = cxx if source.suffix in {".cc", ".cpp", ".cxx"} else compiler
            require(expected and argv and Path(argv[0]).resolve() == expected.resolve(),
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
    if "zephyr_modules" in tools:
        roots.append((tools["zephyr_modules"], b"/XPLAT_MODULES"))
    for root, label in sorted(roots, key=lambda entry: len(str(entry[0])), reverse=True):
        path = os.fsencode(root)
        contents = contents.replace(path + b"/", label + b"/").replace(path + b"=", label + b"=")
    return contents


def configured_units(plan, stage, tools, build_dir):
    commands = {}
    units = project_units(stage, build_dir, plan["sources"], tools["cc"], commands, tools.get("cxx"))
    for invocation in commands.values():
        validate_isa(plan.get("abi", {}), tools.get("machine"), invocation[1:], build_dir)
        if "zephyr_board" in tools:
            board = tools["zephyr_board"]
            required = {"-mcpu=" + board["cpu"], "-mthumb", "-mabi=aapcs", "-D" + board["macro"]}
            forbidden = [a for a in invocation if a.startswith(("-mcpu=", "-mabi=", "-mfloat-abi=", "-marm"))
                         and a not in required and a != "-mfloat-abi=soft"]
            require(required <= set(invocation) and not forbidden, "Zephyr CPU, device or ABI flags differ")
    return units, sha(normalize_paths(encoded(commands), stage, tools))


def cmake_inputs(build_dir, project, sdk, modules=None):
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
        elif modules and source.is_relative_to(modules):
            key = "modules/" + source.relative_to(modules).as_posix()
        elif source.is_relative_to(cmake_root):
            key = "cmake/" + source.relative_to(cmake_root).as_posix()
        else:
            raise ValueError(f"undeclared native CMake input: {source}")
        if key not in files:
            files[key] = file_hash(source)
    require(files, "CMake did not report its configuration dependencies")
    return sha(encoded(files))


def configuration_inputs(build_dir, project, sdk, idf, modules=None):
    config_file = project / "sdkconfig" if idf else build_dir / "zephyr/.config"
    inputs = {"configuration": file_hash(config_file),
              "cmake_inputs_sha256": cmake_inputs(build_dir, project, sdk, modules)}
    if modules:
        # Zephyr includes absolute module roots in generated Kconfig section comments.
        raw = config_file.read_bytes().replace(os.fsencode(modules) + b"/", b"/XPLAT_MODULES/")
        inputs["configuration"] = sha(raw)
        inputs["devicetree_sha256"] = file_hash(build_dir / "zephyr/zephyr.dts")
    if idf:
        # IDF embeds its Git description and the selected application version.
        manifest = json.loads((build_dir / "project_description.json").read_bytes())
        inputs.update(sdk_version=manifest["git_revision"], application_version=manifest["project_version"],
                      sdk_target=manifest["target"])
        flags = build_dir / "toolchain"
        if flags.is_dir():
            # The SDK puts absolute paths to generated specs in ldflags. Lock the relative
            # reference and the transformed bytes separately so fresh staging roots compare.
            inputs["toolchain_responses"] = {
                name: sha((flags / name).read_bytes().replace(os.fsencode(build_dir) + b"/", b"/XPLAT_BUILD/"))
                for name in ("cflags", "cxxflags", "asmflags", "ldflags")}
            specs = {p.relative_to(build_dir).as_posix(): file_hash(p) for p in build_dir.glob("specs/*.specs")}
            if specs:
                inputs["toolchain_specs"] = specs
    return inputs


def managed_exports(plan, stage, build_dir):
    """Use the public include roots actually exported by each vendor CMake registration."""
    managed = plan.get("esp_idf", {}).get("managed", {})
    if not managed:
        return {}
    rows = json.loads((build_dir / "project_description.json").read_bytes())["build_component_info"]
    public = {}
    for name, part in managed.items():
        row = rows[name]
        roots = row.get("include_dirs")
        require(isinstance(roots, list) and all(isinstance(path, str) and path for path in roots),
                f"missing public include declaration: {name}")
        public[name] = set()
        folder = (stage / part["root"]).resolve()
        wrapper = stage / "native-project/components" / name
        for entry in roots:
            # Managed components have a generated CMake wrapper with symlinks
            # back to the unchanged vendor payload, including private headers.
            path = (wrapper / entry).resolve()
            if path == wrapper:
                path = folder
            require(path.is_relative_to(folder) and path.is_dir(), f"managed include escapes {name}: {entry}")
            public[name].add(path)
    return public


def audit_includes(plan, stage, tools, build_dir, units, env):
    # Ninja records dependencies from the actual compiler invocations. The SDK
    # owns native-generated sources. Component headers must be in the frozen IR.
    allowed = compiler_inputs(plan, stage, managed_exports=managed_exports(plan, stage, build_dir))
    for obj, source in units.items():
        deps = subprocess.check_output([tools["ninja"], "-C", build_dir, "-t", "deps", obj], text=True, env=env)
        require("#deps" in deps and "deps not found" not in deps, f"missing native compiler dependencies for {source}")
        for line in deps.splitlines():
            if line.startswith("    "):
                path = (build_dir / line.strip()).resolve()
                require(path in allowed[source] or path in tools["system_headers"] or
                        path.is_relative_to(tools["sdk"]) or path.is_relative_to(build_dir) or
                        ("zephyr_modules" in tools and path.is_relative_to(tools["zephyr_modules"])),
                        f"undeclared native compiler input: {path} for {source}; check module dependencies")


def copy_link_map(source, destination, stage, tools):
    destination.write_bytes(normalize_paths(source.read_bytes(), stage, tools))


def audit_linker_inputs(map_file, directory, stage, tools):
    inputs = [(directory / line.removeprefix("LOAD ")).resolve() for line in map_file.read_text().splitlines()
              if line.startswith("LOAD ")]
    require(inputs, f"no native linker input records in {map_file.name}")
    for path in inputs:
        # GNU Arm ld emits this synthetic row for linker-generated veneers.
        if "zephyr_board" in tools and path == directory / "linker stubs" and not path.exists():
            continue
        require(path.is_file() and (path.is_relative_to(stage) or path.is_relative_to(tools["sdk"]) or
                                   path in tools["runtime_paths"]),
                f"undeclared native linker input: {path}")
