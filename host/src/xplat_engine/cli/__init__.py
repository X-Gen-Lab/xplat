"""Command dispatcher for installed and checkout Host Engine clients."""
import argparse
from pathlib import Path
import subprocess
import sys

from xplat_engine.catalog.inventory import component_inventory, hardware_inventory
from xplat_engine.catalog.paths import platform_root
from xplat_engine.infrastructure.files import encoded, publish
from xplat_engine.model.manifest import ProjectError, read_object
from xplat_engine.resolver import PROFILES, resolve
from xplat_engine.verification.images import inspect_output
from xplat_engine.verification.process import ExecutionInterrupted
from xplat_engine.workspace import find_project


def _emit(data, output=None):
    body = encoded(data)
    if output is None:
        print(body.decode("utf-8"), end="")
    else:
        output.parent.mkdir(parents=True, exist_ok=True)
        publish(output, body)


def product_action(args, root):
    from xplat_engine.product import action
    result = action(args.command, args.product.resolve(), root, args.out_dir, locked=args.locked,
                    archive=getattr(args, "archive", None), expected_sha256=getattr(args, "sha256", None))
    print(result)
    return 0


def read_command(command, argv, root):
    parser = argparse.ArgumentParser(prog="xplat " + command)
    if command == "component":
        parser.add_argument("action", choices=("list", "export", "verify"))
        parser.add_argument("--out-dir", type=Path, help="Cube component export directory")
        parser.add_argument("--native-build", type=Path, help="independent Cube CMake build to verify")
        parser.add_argument("--image-dir", type=Path, help="XPlat build of the same native project")
    if command == "hardware":
        parser.add_argument("action", choices=("list",))
    parser.add_argument("--project", type=Path)
    if command != "hardware":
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
    root = root or platform_root()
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
        if command == "component" and (args.native_build or args.image_dir):
            if args.action != "verify" or not (args.native_build and args.image_dir):
                raise ProjectError("component verify needs both --native-build and --image-dir for image comparison")
        if command == "component" and args.action != "list":
            from xplat_engine.build.components import export_cube, verify_consumer, verify_export
            if path is None or args.out_dir is None:
                raise ProjectError("component export or verify requires a project and --out-dir")
            plan, inputs = resolve(path, root, target=args.target, profile=args.profile)
            contract = (export_cube(plan, inputs, path, root, args.out_dir) if args.action == "export"
                        else verify_export(plan, args.out_dir))
            report = {"action": args.action, "components": contract["components"], "plan_sha256": contract["plan_sha256"]}
            if args.native_build:
                report["elf_sha256"] = verify_consumer(plan, path, args.out_dir, args.native_build, args.image_dir)
            _emit(report)
        elif command == "component" and args.out_dir is not None:
            raise ProjectError("component list does not accept --out-dir")
        elif command == "hardware":
            _emit(hardware_inventory(root, path))
        elif command == "component" and path is None:
            if args.target or args.profile:
                raise ProjectError("select a project to filter its components by target or profile")
            _emit(component_inventory(root))
        elif command in ("inspect", "verify"):
            result = inspect_output(args.out_dir, path, root, target=args.target,
                                    check_current=command == "verify")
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
    from xplat_engine.model.build import OUTPUT_LOCK, TEST_PROOF
    from xplat_engine.verification.attempts import revoke_test_outputs
    owners = [path] if path else [Path.cwd() / name for name in ("project.json", "project.yaml", "project.yml")]
    for owner in owners[:1] if out else owners:
        revoke_test_outputs(owner, out, TEST_PROOF, OUTPUT_LOCK)


def project_action(args, root):
    if args.product:
        try:
            if any(getattr(args, field, None) for field in ("project", "target", "profile")):
                raise ProjectError("--product accepts no single-target or project overrides")
            root = root or platform_root()
        except (OSError, ValueError):
            if args.command == "test":
                from xplat_engine.verification.attempts import revoke_test_outputs
                from xplat_engine.product import PRODUCT_LOCK_FILE, PRODUCT_PROOF
                revoke_test_outputs(args.product.resolve(), args.out_dir, PRODUCT_PROOF, PRODUCT_LOCK_FILE)
            raise
        return product_action(args, root)
    path = None
    try:
        path = find_project(args.project)
        if path is None:
            raise ProjectError("no project manifest; run from the project directory or select one with --project")
        project = read_object(path)
        root = root or platform_root()
        if type(project.get("schema")) is int and project["schema"] == 1:
            raise ProjectError("schema 1 projects require the original XPlat v0.4 checkout or installation")
    except (OSError, ValueError):
        if args.command in {"test", "simulate"}:
            _revoke_project_test(path, args.out_dir)
        raise
    from xplat_engine.build import run
    from xplat_engine.model.build import BuildRequest
    request = BuildRequest(args.command, out_dir=args.out_dir, target=args.target,
                           profile=args.profile, locked=args.locked)
    return run(request, path, root)


def dispatch(argv, root=None):
    if argv and argv[0] in ("flash", "monitor", "debug"):
        from xplat_engine.cli import station
        return station.main(argv[0], argv[1:])
    if argv[:1] == ["idf"]:
        from xplat_engine.cli import idf
        return idf.main(argv[1:], root)
    engineering = ("resolve", "graph", "inspect", "hardware", "component", "verify")
    if argv and argv[0] in engineering:
        return read_command(argv[0], argv[1:], root)
    workspace_commands = ("init", "doctor", "target", "board")
    if argv and argv[0] in workspace_commands:
        from xplat_engine.cli import workspace
        return workspace.main(argv)
    if argv[:1] == ["sdk"]:
        from xplat_engine.cli import native_sdk
        return native_sdk.main(argv[1:])
    if argv[:1] == ["registry"]:
        from xplat_engine.cli import registry
        return registry.main(argv[1:])
    parser = argparse.ArgumentParser(prog="xplat", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for operation in ("flash", "monitor", "debug"):
        commands.add_parser(operation, help=f"plan {operation} or run an authorized ESP-IDF operation")
    commands.add_parser("idf", help="export or prepare ESP-IDF components")
    descriptions = {"resolve": "resolve a project into a frozen build plan", "graph": "show component dependencies",
                    "inspect": "inspect a built image or its memory use", "hardware": "list hardware descriptions",
                    "component": "list, export or verify components", "verify": "verify a built image or product archive",
                    "configure": "resolve and record the platform lock", "build": "compile and link a project",
                    "test": "build and run the declared executor", "simulate": "execute a supported software model",
                    "package": "package a verified project or product"}
    for name in engineering:
        commands.add_parser(name, help=descriptions[name])
    for name in workspace_commands:
        commands.add_parser(name, help={"init": "create a project.json", "doctor": "check build tools",
                                        "target": "list build targets", "board": "list supported boards"}[name])
    commands.add_parser("sdk", help="install or verify pinned SDK runtimes")
    commands.add_parser("registry", help="manage the offline component registry")
    for command in ("configure", "build", "test", "simulate", "package"):
        host = commands.add_parser(command, help=descriptions[command])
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
    args = parser.parse_args(argv)
    project_action(args, root)
    return 0


def main(argv=None):
    try:
        return dispatch(sys.argv[1:] if argv is None else argv)
    except ExecutionInterrupted as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 128 + error.signum
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 1
