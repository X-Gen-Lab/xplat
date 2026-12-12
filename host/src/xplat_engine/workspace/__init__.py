"""Create a consumer project and inspect the toolchain and board catalogue."""
from contextlib import suppress
import os
from pathlib import Path
import re
import shutil
import tempfile

from xplat_engine.infrastructure.toolchain import build_env
from xplat_engine.infrastructure.files import encoded
from xplat_engine.model.manifest import ProjectError, read_document
from xplat_engine.catalog.paths import platform_root
from xplat_engine.catalog.targets import list_targets


def find_project(path=None):
    if path:
        return Path(path).resolve()
    candidates = [p for name in ("project.json", "project.yaml", "project.yml") if (p := Path.cwd() / name).is_file()]
    if len(candidates) > 1:
        raise ProjectError("multiple project manifests found; choose one with --project")
    return candidates[0] if candidates else None


def target_rows(project=None):
    for target in list_targets(platform_root(), project):
        yield (target["id"], target["board"], target["revision"] or "-", target["domain"],
               target["owner"], "composition")


def show_catalog(kind, project=None):
    if kind == "target":
        print("target\tboard\trevision\texecution\tbuild owner\tvariants")
        for row in target_rows(project):
            print(*row, sep="\t")
    else:
        boards = {}
        for target, board, revision, backend, owner, _ in target_rows(project):
            boards.setdefault((board, revision, owner), []).append(f"{target} ({backend})")
        print("board\trevision\tbuild owner\ttargets")
        for (board, rev, owner), targets in boards.items():
            print(board, rev, owner, ", ".join(targets), sep="\t")


COMPOSITION_TEMPLATES = {
    "cube-project": "native/cube-project", "zephyr-stm32": "native/zephyr-stm32",
    "host": "getting-started", "component": "composition", "link": "communication",
    "esp-idf": "native/esp-family", "stm32": "stm32",
}


def init_component(directory, name, template):
    from xplat_engine.resolver import resolve
    example = platform_root() / "examples" / COMPOSITION_TEMPLATES[template]
    project = read_document(example / "project.json")
    project["name"] = name
    if directory.exists() and any(directory.iterdir()):
        raise ValueError("the component template needs a new or empty directory")
    directory.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=directory.parent) as temp:
        stage = Path(temp)
        for entry in project["manifests"]:
            if entry.startswith("@xplat/"):
                continue
            manifest = example / entry
            module = read_document(manifest)
            for path in [manifest, *(manifest.parent / file for file in module["sources"] + module["headers"])]:
                dest = stage / path.resolve().relative_to(example)
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(path, dest)
        for key in project.get("cube", {}).get("files", []):
            path = (example / key).resolve()
            dest = stage / path.relative_to(example)
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, dest)
        (stage / "project.json").write_bytes(encoded(project))
        resolve(stage / "project.json", platform_root())
        directory.mkdir(exist_ok=True)
        # Publish the manifest last. Exclusive creation also protects other init processes.
        created = []
        try:
            for entry in sorted(stage.rglob("*"), key=lambda path: (path == stage / "project.json", path)):
                dest = directory / entry.relative_to(stage)
                if entry.is_dir():
                    dest.mkdir()
                else:
                    os.link(entry, dest)
                created.append((entry, dest))
        except OSError:
            for entry, dest in reversed(created):
                with suppress(OSError):
                    if entry.is_dir():
                        dest.rmdir()
                    elif entry.samefile(dest):
                        dest.unlink()
            raise
    print(f"Created {directory / 'project.json'}")


def init_project(directory, name, template="component"):
    directory = directory.resolve()
    if name is None:
        inferred = re.sub(r"[^a-z0-9-]+", "-", directory.name.lower()).strip("-")
        name = inferred[:48] if inferred[:1].isalpha() else "host-project"
    if not re.fullmatch(r"[a-z][a-z0-9-]{0,47}", name):
        raise ValueError("invalid project name")
    if template in COMPOSITION_TEMPLATES:
        return init_component(directory, name, template)
    from xplat_engine.product import load_product
    product = platform_root() / "products/robot-lab/product.json"
    project, _ = load_product(product, platform_root())
    project["id"] = name
    filename = "product.json"
    directory.mkdir(parents=True, exist_ok=True)
    output = directory / filename
    with tempfile.NamedTemporaryFile(dir=directory, delete=False) as draft:
        source = Path(draft.name)
        try:
            draft.write(encoded(project))
            draft.flush()
            os.link(source, output)
        finally:
            source.unlink(missing_ok=True)
    print(f"Created {output}")


def doctor(target, project=None):
    selected = find_project(project)
    if selected is None and target is None:
        target = "host"
    if target is not None and target not in {row["id"] for row in list_targets(platform_root(), selected)}:
        raise ValueError(f"unregistered target: {target}")
    if selected is None:
        # A project-owned CMake target cannot be represented by an empty probe module.
        example = platform_root() / "examples" / COMPOSITION_TEMPLATES["cube-project"] / "project.json"
        if example.is_file() and read_document(example)["target"] == target:
            selected = example
    from xplat_engine.backends.registry import load_backend
    from xplat_engine.resolver import resolve
    with tempfile.TemporaryDirectory() as work:
        path = Path(work) / "project.json"
        if selected is not None:
            path = selected
        else:
            # Probe using the actual target, architecture and archive declarations.
            module = dict(schema=2, kind="component", id="doctor", version="1.0.0",
                          sources=[], headers=[], provides={}, requires={}, uses=[], dependencies=[])
            (path.parent / "probe.json").write_bytes(encoded(module))
            path.write_bytes(encoded(dict(schema=2, name="doctor", target=target, profile="host",
                                          application="doctor", manifests=["probe.json"], providers={},
                                          tests={target: {"executor": None}})))
        plan, _ = resolve(path, platform_root(), target=target)
        target = plan["target"]
        backend, _ = load_backend(plan["build"]["backend"])
        tools, identity = backend.probe(plan, build_env())
        print(f"TARGET {target} ({plan['board']}@{plan['revision'] or '-'}, {plan['build']['backend']})")
        if "cube" in plan:
            print(f"SDK {plan['cube']['sdk']['name']} {identity['cube_sdk']} for {plan['abi']['part_id']}")
        elif plan["build"]["backend"] == "native":
            config = plan["build"]["config"]
            print(f"SDK {config['framework']} {identity['sdk']['commit']} for {config['board']}")
        for role, tool in sorted(tools.items()):
            if isinstance(tool, (Path, str)):
                version = identity.get(role, {})
                detail = version.get("version") if isinstance(version, dict) else None
                print(f"FOUND {role}: {tool}" + (f" ({detail})" if detail else ""))
    return 0
