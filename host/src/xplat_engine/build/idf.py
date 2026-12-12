"""Export installed components or materialize a verified Component Manager solution."""
from contextlib import contextmanager
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

from xplat_engine.backends.native.components import check_solution, component_file
from xplat_engine.backends.native.environment import native_env
from xplat_engine.backends.native.toolchain import probe
from xplat_engine.infrastructure.toolchain import build_env
from xplat_engine.infrastructure.files import encoded, file_hash, require
from xplat_engine.model.build import read_json, verify_input_digests
from xplat_engine.model.idf import component_name, project_manifest, vendor_solution, verify_metadata, verify_registry
from xplat_engine.model.manifest import fields, read_document, schema
from xplat_engine.model.native_sdk import RELEASES, registry_root
from xplat_engine.resolver import resolve


@contextmanager
def _destination(output):
    output = output.absolute()
    output.parent.mkdir(parents=True, exist_ok=True)
    require(not os.path.lexists(output), f"choose a new destination: {output}")
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        tree = Path(tmp) / "export"
        tree.mkdir()
        yield tree
        tree.rename(output)


def export_components(project, root, requested, output):
    plan, paths = resolve(project, root)
    require("esp_idf" in plan, "component export needs an ESP-IDF project")
    selected = set()
    for name in requested:
        require(name in plan["module_graph"] and name != plan["application"], f"unknown library: {name}")
        selected.add(name)
    for name in reversed(plan["modules"]):
        if name in selected:
            selected.update(plan["module_graph"][name])
    with _destination(output) as tree:
        for name in sorted(selected):
            pkg = plan["packages"][name]
            part_name = component_name(name)
            part = plan["esp_idf"]["components"][part_name]
            folder = tree / part_name
            source = folder / "tree"
            folder.mkdir()
            for key in [*pkg["sources"], *pkg["headers"], *part["ldfragments"]]:
                dest = source / key
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(paths[key], dest)
                require(file_hash(dest) == plan["inputs"][key], f"source changed during export: {key}")
            if "kconfig" in part:
                shutil.copyfile(paths[part["kconfig"]], folder / "Kconfig")
            (folder / "CMakeLists.txt").write_text(component_file(part, source, folder))
            (folder / "idf_component.yml").write_text(
                f'version: "{pkg["version"]}"\ndescription: "XPlat {name}"\ndependencies:\n  idf: ">=5.4,<5.6"\n')
        verify_input_digests(plan["inputs"], {"platform": root.resolve(), "project": project.resolve().parent})
        inventory = {p.relative_to(tree).as_posix(): file_hash(p) for p in sorted(tree.rglob("*")) if p.is_file()}
        (tree / "xplat-components.json").write_bytes(encoded({
            "schema": 1, "components": sorted(selected), "files": inventory,
            "license": "NOASSERTION", "distribution": "internal evaluation"}))


def _component_record(folder, dep, row):
    require(dep["source"]["type"] == "service", f"unsupported managed source {folder.name}")
    require(folder.resolve() == Path(row["dir"]).resolve(), f"component origin changed: {folder.name}")
    require((folder / ".component_hash").read_text().strip() == dep["component_hash"],
            f"component identity changed: {folder.name}")
    files = {}
    for path in sorted(folder.rglob("*")):
        require(not path.is_symlink(), f"component links are not portable: {path}")
        if path.is_file():
            files[path.relative_to(folder).as_posix()] = file_hash(path)
    sources = sorted(Path(p).resolve().relative_to(folder.resolve()).as_posix() for p in row["sources"])
    licenses = [key for key in files if Path(key).name.upper().startswith(("LICENSE", "COPYING"))]
    require(licenses, f"missing license notice: {folder.name}")
    return {"files": files, "sources": sources, "licenses": licenses, "version": dep["version"],
            "source": dep["source"], "component_hash": dep["component_hash"],
            "cmake": {"requires": sorted(set(row["reqs"]) - set(row["managed_reqs"])),
                      "priv_requires": sorted(set(row["priv_reqs"]) - set(row["managed_priv_reqs"]))},
            "requires": sorted(set(row["managed_reqs"] + row["reqs"])),
            "priv_requires": sorted(set(row["managed_priv_reqs"] + row["priv_reqs"]))}


def _select(target, name):
    """Select exactly one supported release before executing any SDK code."""
    supported = {key: value for key, value in RELEASES.items()
                 if key.startswith("esp-idf@") and target in value["targets"]}
    require(supported, f"unsupported ESP-IDF target: {target}")
    if name is None:
        available = [key for key in supported if os.path.lexists(registry_root() / (key + ".json"))]
        if len(supported) == 1:
            name = next(iter(supported))
        elif len(available) == 1:
            name = available[0]
        elif not available and not os.getenv("XPLAT_SDK_HOME") and os.getenv("IDF_PATH"):
            commit = subprocess.check_output(["git", "-C", os.environ["IDF_PATH"], "rev-parse", "HEAD"],
                                             env=build_env(), text=True).strip()
            name = next((key for key, row in supported.items() if row["commit"] == commit), None)
        require(name, f"{target}: use --sdk to select one of {sorted(supported)}")
    require(name in supported, f"{name} does not support target {target}")
    return dict(board=target, framework="esp-idf", sdk_commit=supported[name]["commit"], requires=[])


def _restore(cache, tree):
    """Copy a complete, sealed recovery set. Only regular files may enter the stage."""
    require(cache.is_dir() and not cache.is_symlink(), "choose an existing managed cache directory")
    for path in sorted(cache.rglob("*")):
        dest = tree / path.relative_to(cache)
        require(not path.is_symlink() and (path.is_dir() or path.is_file()), f"invalid cache input: {path}")
        if path.is_file():
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, dest)


def _validate(tree, manifest, config):
    record = read_json(tree / "managed.json")
    schema(record, {"schema", "target", "sdk_commit", "metadata", "components"}, 2, tree)
    require(record["target"] == config["board"] and record["sdk_commit"] == config["sdk_commit"],
            "managed cache targets a different chip or SDK")
    fields(record["metadata"], {"dependencies.lock", "idf_component.yml"}, tree)
    expected = dict(record["metadata"])
    require(file_hash(manifest) == expected["idf_component.yml"], "managed cache manifest differs from request")
    rows = record["components"]
    require(isinstance(rows, dict) and rows, "empty managed cache")
    solution, edges = vendor_solution(tree / "dependencies.lock", config, rows)
    for name, row in rows.items():
        verify_metadata(name, row, solution[name], edges[name])
        expected.update({f"{name}/{file}": digest for file, digest in row["files"].items()})
        verify_registry(tree / name, row)
    actual = {p.relative_to(tree).as_posix(): file_hash(p) for p in tree.rglob("*") if p.is_file()}
    del actual["managed.json"]
    require(actual == expected, "managed cache file inventory or digest changed")


def _solve(manifest, tree, project, config, tools, env):
    """Run IDF Component Manager only during explicit online preparation."""
    main = project / "main"
    main.mkdir()
    shutil.copyfile(manifest, main / "idf_component.yml")
    project_manifest(main / "idf_component.yml")
    (main / "CMakeLists.txt").write_text('idf_component_register()\n')
    (project / "CMakeLists.txt").write_text(
        'cmake_minimum_required(VERSION 3.20)\nset(COMPONENTS main)\n'
        'include("$ENV{IDF_PATH}/tools/cmake/project.cmake")\nproject(xplat_dependencies)\n')
    build = project / "build"
    env["IDF_COMPONENT_MANAGER"] = "1"
    for key in ("HTTPS_PROXY", "https_proxy", "NO_PROXY", "no_proxy", "REQUESTS_CA_BUNDLE", "SSL_CERT_FILE"):
        if key in os.environ:
            env[key] = os.environ[key]
    subprocess.run([tools["cmake"], "-S", project, "-B", build, "-GNinja", f"-DPYTHON={tools['python']}",
                    f"-DCMAKE_MAKE_PROGRAM={tools['ninja']}", "-DIDF_TARGET=" + config["board"],
                    "-DPROJECT_VER=1.0.0"], env=env, check=True)
    lock = project / "dependencies.lock"
    parsed = read_document(lock, format_suffix=".yml")
    description = read_json(build / "project_description.json")
    require(parsed["target"] == config["board"] == description["target"] and
            Path(description["idf_path"]).resolve() == tools["sdk"], "wrong Component Manager target or SDK")
    records = {}
    for key, dep in parsed["dependencies"].items():
        if key == "idf":
            continue
        require(re.fullmatch(r"[a-zA-Z0-9_-]+/[a-zA-Z0-9_-]+", key), "invalid component name")
        name = key.replace("/", "__")
        folder = project / "managed_components" / name
        require(name in description["build_component_info"], f"unused component in locked solution: {name}")
        records[name] = _component_record(folder, dep, description["build_component_info"][name])
        shutil.copytree(folder, tree / name)
    require(records, "no external components were selected")
    shutil.copyfile(lock, tree / "dependencies.lock")
    shutil.copyfile(main / "idf_component.yml", tree / "idf_component.yml")
    (tree / "managed.json").write_bytes(encoded({
        "schema": 2, "target": config["board"], "sdk_commit": config["sdk_commit"], "components": records,
        "metadata": {key: file_hash(tree / key) for key in ("dependencies.lock", "idf_component.yml")}}))


def prepare_components(manifest, target, output, *, sdk=None, cache=None):
    """Resolve online or restore an existing lock without running CMake or the solver."""
    project_manifest(manifest)
    config = _select(target, sdk)
    if cache is not None:
        require(not output.resolve().is_relative_to(cache.resolve()), "choose an output outside the managed cache")
    with _destination(output) as tree, tempfile.TemporaryDirectory() as tmp:
        if cache is not None:
            _restore(cache, tree)
            _validate(tree, manifest, config)
        env = build_env()
        tools, _ = probe({"build": {"config": config, "files": {}}}, env)
        if cache is None:
            _solve(manifest, tree, Path(tmp), config, tools, native_env(config, Path(tmp), tools, env))
            _validate(tree, manifest, config)
        check_solution(tools["python"], tree)
        tools["observed"].verify()
