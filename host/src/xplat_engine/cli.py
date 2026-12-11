"""Command dispatcher for installed and checkout Host Engine clients."""
import argparse
from contextlib import nullcontext
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from .common import file_hash
from .manifest import Inputs, ProjectError, _parse_document, read_document
from .resolver import PROFILES, resolve
from .paths import platform_root
from .workspace import find_project, list_targets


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


def _bundle(args, path, root):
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
    out = out.resolve()
    from .build import OUTPUT_LOCK, input_path, inspect_bundle, output_lock, tested_image
    verify = getattr(args, "command", None) == "verify"
    locked = verify and (out / OUTPUT_LOCK).is_file()
    with output_lock(out, shared=True) if locked else nullcontext():
        image = (out / "current").resolve()
        result = inspect_bundle(image)
        if verify:
            result["test_current"] = False
        if locked:
            try:
                qualified, _, _ = tested_image(out, path)
                if path is not None:
                    roots = {"project": path.parent.resolve(), "platform": root.resolve()}
                    for key, digest in result["ir"]["inputs"].items():
                        if file_hash(input_path(key, roots)) != digest:
                            raise ProjectError(f"lock input digest changed: {key}")
                result["test_current"] = qualified == image
            except (ValueError, OSError):
                pass  # Integrity verification can also inspect a historical generation.
    if path is not None:
        key = "project/" + path.name
        if (result["ir"]["project_file"] != key or
                result["ir"]["inputs"].get(key) != hashlib.sha256(path.read_bytes()).hexdigest()):
            raise ProjectError("the selected output belongs to another project document")
    if args.target is not None and result["ir"]["target"] != args.target:
        raise ProjectError("the selected output belongs to another target")
    return result


def _hardware_inventory(root, project_path):
    packages = {}
    for category in ("architectures", "cores", "socs", "parts", "boards"):
        entries = []
        for path in sorted((root / "platform/hardware" / category).rglob("*.json")):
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
    for directory in ("platform/components", "platform/contracts", "platform/providers", "platform/runtime", "platform/sdk"):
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
    from .product import action
    result = action(args.command, args.product.resolve(), root, args.out_dir, locked=args.locked,
                    archive=getattr(args, "archive", None), expected_sha256=getattr(args, "sha256", None))
    print(result)
    return 0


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
        parser.add_argument("--require-test", action="store_true", help="require a successful current test of a single image")
        parser.set_defaults(command=command, locked=True)
    args = parser.parse_args(argv)
    try:
        if command == "verify" and args.product:
            if args.project or args.target or args.require_test or not args.archive:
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
            result = _bundle(args, path, root)
            if command == "verify":
                if args.require_test and not result["test_current"]:
                    raise ProjectError("the selected image has no successful current test")
                _emit({"verified": True, "test_current": result["test_current"],
                       "target": result["ir"]["target"], "files": result["manifest"]["files"]})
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


def _revoke_project_test(path, out):
    from .build import OUTPUT_LOCK, TEST_PROOF
    from .common import revoke_test_outputs
    owners = [path] if path else [Path.cwd() / name for name in ("project.json", "project.yaml", "project.yml")]
    for owner in owners[:1] if out else owners:
        revoke_test_outputs(owner, out, TEST_PROOF, OUTPUT_LOCK)


def project_action(args, root, allow_reference_default):
    if args.product:
        if any(getattr(args, field, None) for field in ("project", "target", "profile", "board", "revision", "runtime")):
            if args.command == "test":
                from .common import revoke_test_outputs
                from .product import PRODUCT_LOCK_FILE, PRODUCT_PROOF
                revoke_test_outputs(args.product.resolve(), args.out_dir, PRODUCT_PROOF, PRODUCT_LOCK_FILE)
            raise ProjectError("--product accepts no single-target or project overrides")
        return product_action(args, root)
    path = None
    project = None
    try:
        path = find_project(args.project)
        if path is None and not allow_reference_default:
            raise ProjectError("no project manifest; run from the project directory or select the manifest with --project")
        if path is not None:
            # Historical schema 1 consumers can select their own JSON filename.
            suffix = path.suffix.lower()
            project = _parse_document(path.read_bytes(), suffix if suffix in (".yaml", ".yml") else ".json", path)
            if not isinstance(project, dict) or type(project.get("schema")) is not int or project["schema"] not in (1, 2):
                raise ProjectError("expected project schema 1 or 2")
            if suffix in (".yaml", ".yml") and project["schema"] != 2:
                raise ProjectError("YAML projects require composition schema 2")
    except (OSError, ValueError):
        if args.command in {"test", "simulate"}:
            _revoke_project_test(path, args.out_dir)
        raise
    if project is not None and project["schema"] == 2:
        if any(getattr(args, field, None) for field in ("board", "revision", "runtime")):
            raise ProjectError("composition targets do not accept --board, --revision or --runtime")
        from .build import run
        run(args, path, root)
        return
    if args.command in {"test", "simulate"}:
        _revoke_project_test(path, args.out_dir)
    from .legacy import reference_action
    reference_action(args, path, project)


def dispatch(argv, root, default_template, allow_reference_default=False):
    engineering = ("resolve", "graph", "inspect", "hardware", "component", "verify")
    if argv and argv[0] in engineering:
        return read_command(argv[0], argv[1:], root)
    workspace_commands = ("init", "doctor", "target", "board")
    if argv and argv[0] in workspace_commands:
        from . import workspace
        return workspace.main(argv, default_template=default_template)
    if argv[:1] == ["resources"]:
        from . import reference_resources as resources
        return resources.main(argv[1:])
    if argv[:1] == ["registry"]:
        from . import registry
        return registry.main(argv[1:])
    from .reference import add_replay_commands
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for name in engineering:
        commands.add_parser(name)
    for name in workspace_commands:
        commands.add_parser(name, help={"init": "create a project.json", "doctor": "check build tools",
                                        "target": "list build targets", "board": "list supported boards"}[name])
    commands.add_parser("registry", help="manage the offline component registry")
    commands.add_parser("resources", help="validate the board resource plan")
    for command in ("configure", "build", "test", "simulate", "package"):
        host = commands.add_parser(command)
        host.add_argument("--project", type=Path)
        if command != "simulate":
            host.add_argument("--product", type=Path)
        else:
            host.set_defaults(product=None)
        host.add_argument("--out-dir", type=Path)
        host.add_argument("--locked", action="store_true", help="require exact match with platform.lock")
        host.add_argument("--target", help="select a registered build target")
        host.add_argument("--profile", choices=PROFILES,
                          help="override the resource profile in a schema 2 project")
        if command in ("configure", "build"):
            host.add_argument("--runtime", action="store_true", help="select the streaming runtime application")
            host.add_argument("--board", help="require this board identity")
            host.add_argument("--revision", help="require this board contract revision")
    add_replay_commands(commands)
    args = parser.parse_args(argv)
    if args.command in ("flash", "restore", "cross-build"):
        from .legacy import reference_action
        reference_action(args)
    else:
        project_action(args, root, allow_reference_default)
    return 0


def main(argv=None, *, default_template="component", allow_reference_default=False):
    try:
        return dispatch(sys.argv[1:] if argv is None else argv, platform_root(), default_template, allow_reference_default)
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 1
