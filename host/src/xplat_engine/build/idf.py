"""Export installed components or materialize a verified Component Manager solution."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

from xplat_engine.backends.native.components import component_file
from xplat_engine.infrastructure.files import encoded, file_hash, require
from xplat_engine.model.build import read_json, verify_input_digests
from xplat_engine.model.idf import component_name, vendor_solution, verify_metadata, verify_registry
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


def prepare_components(manifest, target, output):
    """Network phase only. Let the installed SDK solve versions and produce dependencies.lock."""
    require(re.fullmatch("esp[a-z0-9]+", target), "invalid IDF target")
    sdk = os.getenv("IDF_PATH")
    python = os.getenv("XPLAT_NATIVE_PYTHON")
    require(sdk and python, "activate the selected ESP-IDF environment first")
    with _destination(output) as tree, tempfile.TemporaryDirectory() as tmp:
        project = Path(tmp)
        main = project / "main"
        main.mkdir()
        shutil.copyfile(manifest, main / "idf_component.yml")
        (main / "CMakeLists.txt").write_text('idf_component_register()\n')
        (project / "CMakeLists.txt").write_text(
            'cmake_minimum_required(VERSION 3.20)\nset(COMPONENTS main)\n'
            'include("$ENV{IDF_PATH}/tools/cmake/project.cmake")\nproject(xplat_dependencies)\n')
        build = project / "build"
        subprocess.run(["cmake", "-S", project, "-B", build, "-GNinja", "-DPYTHON=" + python,
                        "-DIDF_TARGET=" + target, "-DPROJECT_VER=1.0.0"],
                       env=dict(os.environ, IDF_COMPONENT_MANAGER="1"), check=True)
        # PyYAML is supplied by the selected SDK, independent of the Host interpreter.
        lock = project / "dependencies.lock"
        parsed = json.loads(subprocess.check_output([python, "-I", "-c",
            "import yaml,json,sys;print(json.dumps(yaml.safe_load(open(sys.argv[1]))))", lock]))
        description = read_json(build / "project_description.json")
        require(parsed["target"] == target == description["target"], "wrong Component Manager target")
        sdk_revision = subprocess.check_output(["git", "-C", sdk, "rev-parse", "HEAD"], text=True).strip()
        records = {}
        for key, dep in parsed["dependencies"].items():
            if dep["source"]["type"] == "idf":
                continue
            require(re.fullmatch(r"[a-zA-Z0-9_-]+/[a-zA-Z0-9_-]+", key), "invalid component name")
            name = key.replace("/", "__")
            folder = project / "managed_components" / name
            require(name in description["build_component_info"], f"unused component in locked solution: {name}")
            records[name] = _component_record(folder, dep, description["build_component_info"][name])
            verify_registry(folder, records[name])
            shutil.copytree(folder, tree / name)
        require(records, "no external components were selected")
        shutil.copyfile(lock, tree / "dependencies.lock")
        shutil.copyfile(main / "idf_component.yml", tree / "idf_component.yml")
        config = dict(board=target, framework="esp-idf", sdk_commit=sdk_revision)
        solution, edges = vendor_solution(tree / "dependencies.lock", config, records)
        for name, record in records.items():
            verify_metadata(name, record, solution[name], edges[name])
        (tree / "managed.json").write_bytes(encoded({
            "schema": 2, "target": target, "sdk_commit": sdk_revision, "components": records,
            "metadata": {key: file_hash(tree / key) for key in ("dependencies.lock", "idf_component.yml")}}))
