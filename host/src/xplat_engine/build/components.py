"""Publish a resolved portable component tree for consumption by a native project."""
from contextlib import contextmanager
import os
from pathlib import Path
import shutil
import tempfile

from xplat_engine.backends.native.cube import component_file
from xplat_engine.infrastructure.files import encoded, file_hash, require, sha
from xplat_engine.model.build import verify_input_digests


@contextmanager
def destination(output):
    output = output.absolute()
    output.parent.mkdir(parents=True, exist_ok=True)
    require(not os.path.lexists(output), f"choose a new destination: {output}")
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        tree = Path(tmp) / "export"
        tree.mkdir()
        yield tree
        tree.rename(output)


def export_contract(plan):
    require("cube" in plan, "component export requires a native Cube project")
    files = {"tree/" + key: plan["inputs"][key] for key in [*plan["sources"], *plan["headers"]]}
    files["CMakeLists.txt"] = sha(component_file(plan).encode())
    return dict(schema=1, target=plan["target"], board=plan["board"], abi=plan["abi"], owner=plan["owner"],
                sdk=plan["cube"]["sdk"]["sha256"], resources=plan["resource_assignments"],
                components=plan["modules"], packages=plan["packages"], dependencies=plan["module_graph"],
                files=files, plan_sha256=sha(encoded(plan)))


def verify_export(plan, output):
    contract = export_contract(plan)
    require(not output.is_symlink() and output.is_dir(), "choose a regular Cube component directory")
    files = {}
    for path in output.rglob("*"):
        require(not path.is_symlink() and (path.is_dir() or path.is_file()), f"invalid Cube export: {path}")
        if path.is_file():
            files[path.relative_to(output).as_posix()] = file_hash(path)
    require(files == {**contract["files"], "xplat-components.json": sha(encoded(contract))},
            "Cube export does not match the resolved component or SDK contract")
    return contract


def export_cube(plan, paths, project, root, output):
    contract = export_contract(plan)
    with destination(output) as folder:
        for key in [*plan["sources"], *plan["headers"]]:
            dest = folder / "tree" / key
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(paths[key], dest)
        (folder / "CMakeLists.txt").write_bytes(component_file(plan).encode())
        (folder / "xplat-components.json").write_bytes(encoded(contract))
        verify_export(plan, folder)
        verify_input_digests(plan["inputs"], {"platform": root.resolve(), "project": project.resolve().parent})
    return contract


def verify_consumer(plan, project, export, native_build, image):
    """Compare an independent CMake build with the image produced from the same frozen project."""
    from xplat_engine.model.native_sdk import source_sdk
    from xplat_engine.verification.images import inspect_bundle
    bundle = inspect_bundle((image / "current").resolve())
    require(bundle["ir"] == plan, "Cube image belongs to a different project or SDK contract")
    files = bundle["manifest"]["files"]
    directory = native_build.resolve()
    compiler = shutil.which(os.environ.get("CROSS", "arm-none-eabi-") + "gcc")
    require(compiler, "missing Cube compiler")
    sdk, identity = source_sdk(plan["build"]["config"]["sdk"])
    require(identity == plan["cube"]["sdk"], "Cube SDK changed during verification")
    roots = [(sdk, "/XPLAT_SDK"), (Path(compiler).resolve().parent.parent, "/XPLAT_TOOLCHAIN"),
             (project.resolve().parent, "/XPLAT/project"), (export.resolve(), "/XPLAT/native-export"),
             (directory, "/XPLAT/native-build")]
    for name in ("app.elf", "compile_commands.json", "link.map"):
        path = directory / name
        require(path.is_file() and not path.is_symlink(), f"invalid Cube output: {name}")
        raw = path.read_bytes()
        if name != "app.elf":
            for root, label in sorted(roots, key=lambda row: len(str(row[0])), reverse=True):
                raw = raw.replace(os.fsencode(root), label.encode())
        require(sha(raw) == files.get(name), f"native Cube consumer differs from frozen image: {name}")
    return files["app.elf"]
