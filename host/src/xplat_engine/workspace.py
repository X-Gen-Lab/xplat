"""Create a consumer project and inspect the toolchain and board catalogue."""
import argparse
from contextlib import suppress
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

from .common import build_env, encoded
from .manifest import Inputs, ProjectError, read_document
from .paths import platform_root
from .targets import TargetCatalog


def find_project(path=None):
    if path:
        return Path(path).resolve()
    candidates = [p for name in ("project.json", "project.yaml", "project.yml") if (p := Path.cwd() / name).is_file()]
    if len(candidates) > 1:
        raise ProjectError("multiple project manifests found; choose one with --project")
    return candidates[0] if candidates else None


def list_targets(root, path):
    data = read_document(path) if path else {}
    catalog = TargetCatalog(Inputs(path.parent if path else root, root), data)
    rows = []
    for name in catalog.names():
        data = catalog.get(name).data
        row = {key: data.get(key) for key in ("id", "board", "revision", "domain", "image", "backend")}
        rows.append(dict(row, owner=data.get("owner", "platform-owned")))
    return rows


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


COMPOSITION_TEMPLATES = {"host": "getting-started", "component": "composition", "link": "communication"}


def init_component(directory, name, template):
    from .resolver import resolve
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
    registered = {row["id"] for row in list_targets(platform_root(), selected)}
    if target not in registered:
        raise ValueError(f"unregistered target: {target}")
    from xplat_engine.backends import plugin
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
                                          application="doctor", manifests=["probe.json"], providers={})))
        plan, _ = resolve(path, platform_root(), target=target)
        backend, _ = plugin("backends", plan["build"]["backend"])
        tools, _ = backend.probe(plan, build_env())
        for role, tool in sorted(tools.items()):
            print(f"FOUND {role}: {tool}")
    return 0


def main(argv):
    parser = argparse.ArgumentParser(prog="xplat")
    commands = parser.add_subparsers(dest="command", required=True)
    init = commands.add_parser("init", help="create an external project")
    init.add_argument("directory", nargs="?", type=Path, default=Path("."))
    init.add_argument("--name")
    init.add_argument("--template", choices=(*COMPOSITION_TEMPLATES, "robot"), default="component",
                      help="project template (default: component)")
    check = commands.add_parser("doctor", help="check build tools in the current environment")
    check.add_argument("--target", default="host")
    check.add_argument("--project", type=Path)
    for key in ("board", "target"):
        show = commands.add_parser(key)
        show.add_argument("action", choices=("list",))
        show.add_argument("--project", type=Path, help="include project-supplied target manifests")
    args = parser.parse_args(argv)
    try:
        if args.command == "doctor":
            return doctor(args.target, args.project)
        if args.command == "init":
            init_project(args.directory, args.name, args.template)
        else:
            show_catalog(args.command, args.project)
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 1
    return 0
