"""Installed CLI bootstrap and read-only host engineering commands."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from .manifest import Inputs, ProjectError, read_document
from .resolver import PROFILES, resolve
from .targets import TargetCatalog


def platform_root():
    selected = os.environ.get("XPLAT_ROOT")
    if selected:
        root = Path(selected).expanduser().resolve()
    else:
        here = Path(__file__).resolve().parent
        root = here / "_platform" if (here / "_platform/xplat.py").is_file() else here.parent
    if not (root / "xplat.py").is_file() or not (root / "profiles/host.json").is_file():
        raise ProjectError(f"invalid XPlat platform directory: {root}")
    return root


def main():
    try:
        root = platform_root()
        # The versioned SDK snapshot provides the legacy CLI and its reference tools.
        sys.path.insert(0, str(root))
        import xplat
        return xplat.main(default_template="component")
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 1


def find_project(path=None):
    if path:
        return Path(path).resolve()
    candidates = [p for name in ("project.json", "project.yaml", "project.yml") if (p := Path.cwd() / name).is_file()]
    if len(candidates) > 1:
        raise ProjectError("multiple project manifests found; choose one with --project")
    return candidates[0] if candidates else None


def _emit(data, output=None):
    body = json.dumps(data, ensure_ascii=False, sort_keys=True, indent=2) + "\n"
    if output is None:
        print(body, end="")
    else:
        output.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=output.parent, delete=False) as draft:
            draft_path = Path(draft.name)
        try:
            draft_path.write_text(body, encoding="utf-8")
            os.replace(draft_path, output)
        finally:
            draft_path.unlink(missing_ok=True)


def _bundle(args, path):
    if args.out_dir:
        out = args.out_dir
    elif path:
        spec = read_document(path)
        from .manifest import identifier
        target = args.target or spec.get("target")
        identifier(target, "target")
        out = path.parent / "build" / target
    else:
        raise ProjectError("specify --out-dir or select a project")
    from tools.composition_build import inspect_bundle
    result = inspect_bundle(out / "current")
    if path is not None:
        key = "project/" + path.name
        if (result["ir"]["project_file"] != key or
                result["ir"]["inputs"].get(key) != hashlib.sha256(path.read_bytes()).hexdigest()):
            raise ProjectError("the selected output belongs to another project document")
    if args.target is not None and result["ir"]["target"] != args.target:
        raise ProjectError("the selected output belongs to another target")
    return result


def list_targets(root, path):
    data = read_document(path) if path else {}
    catalog = TargetCatalog(Inputs(path.parent if path else root, root), data)
    rows = []
    for name in catalog.names():
        data = catalog.get(name).data
        row = {key: data.get(key) for key in ("id", "board", "revision", "domain", "image", "backend")}
        rows.append(dict(row, owner=data.get("owner", "platform-owned")))
    return rows


def _hardware_inventory(root, project_path):
    packages = {}
    for category in ("architectures", "cores", "socs", "parts", "boards"):
        entries = []
        for path in sorted((root / "hardware" / category).rglob("*.json")):
            data = read_document(path)
            if isinstance(data, dict) and "id" in data:
                entry = {"id": data["id"], "manifest": path.relative_to(root).as_posix()}
                if "revision" in data:
                    entry["revision"] = data["revision"]
                entries.append(entry)
        packages[category] = entries
    return dict(packages, targets=list_targets(root, project_path))


def _component_inventory(root):
    rows = []
    inputs = Inputs(root, root)
    for directory in ("components", "contracts", "providers", "runtime", "sdk"):
        for path in sorted((root / directory).rglob("*.json")):
            data = read_document(path)
            if (not isinstance(data, dict) or data.get("schema") != 2
                    or data.get("kind") not in ("component", "provider")):
                continue
            row = {key: data[key] for key in ("id", "kind", "version")}
            row["manifest"] = "platform/" + path.relative_to(root).as_posix()
            for field in ("sources", "headers"):
                row[field] = [inputs.reference(name, "platform", path.parent, row["manifest"])[1]
                              for name in data[field]]
            if row["sources"] or row["headers"]:
                rows.append(row)
    return sorted(rows, key=lambda row: (row["id"], row["manifest"]))


def product_action(args, root):
    try:
        from .product import action
    except ModuleNotFoundError as error:
        if error.name != "xplat_engine.product":
            raise
        raise ProjectError("this platform installation has no product build driver") from error
    return action(args.command, args.product.resolve(), root, args.out_dir, locked=args.locked,
                  archive=getattr(args, "archive", None), expected_sha256=getattr(args, "sha256", None))


def read_command(command, argv, root):
    parser = argparse.ArgumentParser(prog="xplat " + command)
    if command in ("hardware", "component"):
        parser.add_argument("action", choices=("list",))
    parser.add_argument("--project", type=Path)
    parser.add_argument("--target")
    if command in ("graph", "resolve", "component"):
        parser.add_argument("--profile", choices=PROFILES)
    if command in ("resolve", "graph"):
        parser.add_argument("--output", type=Path)
    if command == "graph":
        parser.add_argument("--resources", action="store_true", help="show resolved device and resource ownership")
    if command in ("inspect", "verify"):
        parser.add_argument("--out-dir", type=Path)
    if command == "inspect":
        parser.add_argument("--memory", action="store_true", help="show linked and measured sections")
    if command == "verify":
        parser.add_argument("--product", type=Path)
        parser.add_argument("--archive", type=Path)
        parser.add_argument("--sha256", help="independently pinned product archive SHA-256")
        parser.set_defaults(command=command, locked=True)
    args = parser.parse_args(argv)
    try:
        if command == "verify" and args.product:
            if args.project or args.target or not args.archive:
                raise ProjectError("verify --product requires --archive and accepts no single-target selection")
            return product_action(args, root)
        if command == "verify" and (args.archive or args.sha256):
            raise ProjectError("--archive and --sha256 require a product manifest")
        if command in ("inspect", "verify") and args.out_dir is not None and args.project is None:
            path = None
        else:
            path = find_project(args.project)
        if command == "hardware":
            _emit(_hardware_inventory(root, path))
        elif command == "component" and path is None:
            if args.target or args.profile:
                raise ProjectError("select a project to filter its components by target or profile")
            _emit(_component_inventory(root))
        elif command in ("inspect", "verify"):
            result = _bundle(args, path)
            if command == "verify":
                _emit({"verified": True, "target": result["ir"]["target"], "files": result["manifest"]["files"]})
            else:
                _emit(result["resources"] if args.memory else result)
        else:
            if path is None:
                raise ProjectError("no project manifest; choose one with --project")
            plan, inputs = resolve(path, root, target=args.target, profile=args.profile)
            if getattr(args, "output", None) and args.output.resolve() in inputs.values():
                raise ProjectError("choose an output outside the resolved input files")
            if command == "resolve":
                _emit(plan, args.output)
            elif command == "graph":
                keys = (("board", "device_bindings", "resource_assignments", "initialization") if args.resources
                        else ("application", "module_graph", "providers"))
                _emit({key: plan[key] for key in keys}, args.output)
            else:
                _emit([dict(id=name, **plan["packages"][name]) for name in plan["modules"]])
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 1
    return 0
