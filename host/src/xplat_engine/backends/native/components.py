"""Translate the frozen component DAG into the ESP-IDF build and check SDK observations."""
import json
import os
from pathlib import Path
import shutil
import subprocess

from xplat_engine.backends.native.configuration import check_idf_config, merged_defaults
from xplat_engine.backends.native.contract import cmake_string
from xplat_engine.infrastructure.files import require
from xplat_engine.infrastructure.toolchain import build_env
from xplat_engine.model.build import read_json


def _directory(project, name):
    return project / "main" if name == "main" else project / "components" / name


def component_file(part, base, directory, *, prefix_map=None):
    args = []
    for key, role in (("sources", "SRCS"), ("include_dirs", "INCLUDE_DIRS"),
                      ("priv_include_dirs", "PRIV_INCLUDE_DIRS"), ("ldfragments", "LDFRAGMENTS")):
        if part[key]:
            args.append(role + " " + " ".join(cmake_string(os.path.relpath(base / path, directory))
                                             for path in part[key]))
    for key in ("requires", "priv_requires"):
        if part[key]:
            args.append(key.upper() + " " + " ".join(part[key]))
    result = "idf_component_register(\n    " + "\n    ".join(args) + "\n)\n"
    if prefix_map is not None and part["sources"]:
        result += f"target_compile_options(${{COMPONENT_LIB}} PRIVATE {cmake_string(prefix_map)})\n"
    return result


def _managed_project(project, stage, name, part):
    # IDF ordinarily injects manifest edges during its early CMake script pass.
    # Replay the solved edges without launching another solver or modifying the
    # cached registry payload. Resolve each compiler path back to its staged input.
    folder = _directory(project, name)
    root = stage / part["root"]
    folder.mkdir(parents=True)
    for item in root.iterdir():
        if item.name != "CMakeLists.txt":
            (folder / item.name).symlink_to(item, target_is_directory=item.is_dir())
    lines = [f'include({cmake_string(str(root / "CMakeLists.txt"))})', 'if(CMAKE_SCRIPT_MODE_FILE)']
    for field in ("requires", "priv_requires"):
        if part["vendor_edges"][field]:
            # Some vendor components supply short aliases when the manager
            # is off. Resolve aliases to the fully qualified solver identity.
            edges = part["vendor_edges"][field]
            short = [edge.split("__", 1)[1] for edge in edges]
            lines += [f'  list(REMOVE_ITEM __component_{field} {" ".join(short)})',
                      f'  list(APPEND __component_{field} {" ".join(edges)})',
                      f'  list(REMOVE_DUPLICATES __component_{field})']
    lines += ['elseif(COMPONENT_LIB AND NOT CONFIG_ONLY)',
              f'  target_compile_options(${{COMPONENT_LIB}} PRIVATE {cmake_string(f"-ffile-prefix-map={stage}=/XPLAT")})',
              'endif()']
    (folder / "CMakeLists.txt").write_text("\n".join(lines) + "\n")


_CHECK_SOLUTION = """
import sys, yaml
from pathlib import Path
from idf_component_tools.manager import ManifestManager
from idf_component_tools.utils import ProjectRequirements
from idf_component_tools.semver import SimpleSpec, Version

root = Path(sys.argv[1])
manifest = ManifestManager(root / "idf_component.yml", "main").load()
lock = yaml.safe_load((root / "dependencies.lock").read_bytes())
if not ProjectRequirements([manifest]).matches_manifest_hash(lock["manifest_hash"]):
    raise ValueError("native Component Manager request digest mismatch")
rows = lock["dependencies"]
constraints = [(dep.name, str(dep.version_spec)) for dep in manifest.raw_requirements]
for row in rows.values():
    constraints.extend((dep["name"], dep["version"]) for dep in row.get("dependencies", []))
for name, constraint in constraints:
    if not SimpleSpec(constraint).match(Version(rows[name]["version"])):
        raise ValueError(f"unsatisfied locked component version for {name} ({constraint})")
"""


def check_solution(python, cache):
    """Recheck the official Manager manifest hash and semantic version constraints offline."""
    env = dict(build_env(), PIP_NO_INDEX="1", GIT_ALLOW_PROTOCOL="", IDF_COMPONENT_MANAGER="0")
    check = subprocess.run([python, "-I", "-B", "-c", _CHECK_SOLUTION, cache.resolve()], cwd=cache, env=env,
                           text=True, capture_output=True)
    last = (check.stderr.strip() or "missing output").splitlines()[-1]
    require(check.returncode == 0, "Component Manager rejected the prepared solution: " + last)


def write_project(plan, stage, tools, args):
    project = stage / "native-project"
    config = plan["build"]["config"]
    spec = plan["esp_idf"]
    for name, part in spec["components"].items():
        directory = _directory(project, name)
        directory.mkdir(parents=True)
        if "kconfig" in part:
            shutil.copyfile(stage / part["kconfig"], directory / "Kconfig")
        (directory / "CMakeLists.txt").write_text(component_file(
            part, stage, directory, prefix_map=f"-ffile-prefix-map={stage}=/XPLAT"))
    if spec["partitions"]:
        shutil.copyfile(stage / spec["partitions"], project / "partitions.csv")
    values = merged_defaults(plan, stage, literals=True)
    (project / "sdkconfig.defaults").write_text("".join(f"{key}={val}\n" for key, val in values.items()))
    args.extend(["-DCCACHE_ENABLE=0", "-DIDF_TARGET=" + config["board"], "-DPYTHON=" + str(tools["python"]),
                 "-DPROJECT_VER=" + plan["packages"][plan["application"]]["version"],
                 "-DSDKCONFIG_DEFAULTS=" + str(project / "sdkconfig.defaults")])
    if spec["managed"]:
        cache = (stage / next(iter(spec["managed"].values()))["root"]).parent
        check_solution(tools["python"], cache)
    for name, part in spec["managed"].items():
        _managed_project(project, stage, name, part)
    (project / "CMakeLists.txt").write_text(
        'cmake_minimum_required(VERSION 3.20)\nset(COMPONENTS main)\n'
        'include("$ENV{IDF_PATH}/tools/cmake/project.cmake")\nproject(xplat_native)\n')


def check_project(plan, stage):
    build = stage / "native-build"
    project = stage / "native-project"
    desc = read_json(build / "project_description.json")
    menu = json.loads((build / "config/kconfig_menus.json").read_bytes())
    check_idf_config(plan, stage, menu)
    observed = desc["build_component_info"]
    expected = plan["esp_idf"]["components"]
    require({key for key in observed if key == "main" or key.startswith("xp_")} == set(expected),
            "ESP-IDF component selection differs from the frozen module graph")
    for name, part in expected.items():
        row = observed[name]
        folder = _directory(project, name)
        require(Path(row["dir"]).resolve() == folder, f"ESP-IDF component origin changed: {name}")
        require({Path(s).resolve() for s in row["sources"]} == {stage / s for s in part["sources"]},
                f"ESP-IDF source ownership differs for {name}")
        for key, actual in (("requires", "reqs"), ("priv_requires", "priv_reqs")):
            require(set(row[actual]) == set(part[key]), f"ESP-IDF {key} differs for {name}: {row[actual]}")
        if "kconfig" in part:
            require((folder / "Kconfig").read_bytes() == (stage / part["kconfig"]).read_bytes(),
                    f"generated Kconfig changed for {name}")
    for name, part in plan["esp_idf"]["managed"].items():
        require(name in observed, f"managed component was omitted: {name}")
        row = observed[name]
        require(Path(row["dir"]).resolve() == _directory(project, name) and
                {Path(s).resolve() for s in row["sources"]} == {stage / path for path in part["sources"]},
                f"managed component sources differ: {name}")
        for expected_key, key in (("requires", "reqs"), ("priv_requires", "priv_reqs")):
            require(set(row[key]) == set(part[expected_key]), f"managed component dependencies differ: {name}")
    if plan["esp_idf"]["partitions"]:
        require((project / "partitions.csv").read_bytes() == (stage / plan["esp_idf"]["partitions"]).read_bytes(),
                "generated partition table changed")
