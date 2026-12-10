#!/usr/bin/env python3
"""Configure, build, test and package XPlat projects and registered reference targets."""
import argparse
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parent
SDK = ROOT / "sdk"
TARGET = {"os": "linux", "arch": "x86_64", "toolchain": "gcc"}
HOST_CATALOG = Path("contracts/host-v1.json")


class ProjectError(ValueError):
    pass


def unique_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ProjectError(f"duplicate JSON key: {key}")
        result[key] = value
    return result


def fields(value, expected, place):
    if not isinstance(value, dict):
        raise ProjectError(f"{place} must be an object")
    missing = expected - value.keys()
    extra = value.keys() - expected
    if missing or extra:
        raise ProjectError(f"{place} fields: missing {sorted(missing)}, unknown {sorted(extra)}")


def strings(value, place):
    if not isinstance(value, list) or not all(isinstance(s, str) and s for s in value):
        raise ProjectError(f"{place} must be a list of nonempty strings")
    if len(value) != len(set(value)):
        raise ProjectError(f"duplicate name in {place}")
    return set(value)


def catalog_id(value, place):
    if not isinstance(value, str) or not re.fullmatch(r"[a-z][a-z0-9]*(?:[.-][a-z0-9]+)*", value):
        raise ProjectError(f"invalid {place}: {value!r}")


def release_version(value, place):
    number = r"(?:0|[1-9][0-9]*)"
    if not isinstance(value, str) or not re.fullmatch(rf"{number}\.{number}\.{number}", value):
        raise ProjectError(f"{place} must be a stable major.minor.patch version")


def contract_major(value, place):
    if type(value) is not int or value < 1:
        raise ProjectError(f"{place} must be a positive integer contract major")


def read_manifest(root, relative, digests):
    raw = (root / relative).read_bytes()
    digests[relative.as_posix()] = sha(raw)
    try:
        data = json.loads(raw, object_pairs_hook=unique_keys)
    except (ValueError, UnicodeDecodeError) as error:
        raise ProjectError(f"{relative}: {error}") from error
    if not isinstance(data, dict) or type(data.get("schema")) is not int or data["schema"] != 1:
        raise ProjectError(f"unsupported manifest schema in {relative}")
    return data


@dataclass
class HostCatalog:
    host: dict
    component: dict
    bindings: dict
    digests: dict


def validate_host_catalog(root, host):
    fields(host, {"schema", "target", "application", "exclusive_resources",
                  "capabilities", "providers"}, "host catalog")
    if host["target"] != TARGET:
        raise ProjectError("catalog target does not match Linux x86_64 GCC backend")
    resources = strings(host["exclusive_resources"], "host exclusive_resources")
    for resource in resources:
        catalog_id(resource, "resource id")
    capabilities = host["capabilities"]
    if not isinstance(capabilities, dict) or not isinstance(host["providers"], dict):
        raise ProjectError("capabilities and providers must be objects")
    for cap, definition in capabilities.items():
        catalog_id(cap, "capability id")
        fields(definition, {"major", "contract"}, cap)
        contract_major(definition["major"], cap)
        if not isinstance(definition["contract"], str) or not definition["contract"].strip():
            raise ProjectError(f"empty capability contract: {cap}")

    bindings = {}
    for provider, definition in host["providers"].items():
        catalog_id(provider, "provider id")
        fields(definition, {"version", "provides", "contract_major", "binding_source"}, provider)
        release_version(definition["version"], provider)
        cap = definition["provides"]
        catalog_id(cap, "provided capability")
        contract_major(definition["contract_major"], provider)
        if cap not in capabilities or capabilities[cap]["major"] != definition["contract_major"]:
            raise ProjectError(f"incompatible provider contract: {provider} for {cap}")
        if cap in bindings:
            raise ProjectError(f"multiple build-time providers for {cap}: {bindings[cap]}, {provider}")
        source = definition["binding_source"]
        if not isinstance(source, str) or not source:
            raise ProjectError(f"invalid binding_source for {provider}")
        path = (root / source).resolve()
        if (not path.is_relative_to((root / "sdk").resolve()) or path.suffix != ".c"
                or path.relative_to(root).as_posix() != source or not path.is_file()):
            raise ProjectError(f"missing or noncanonical SDK binding_source for {provider}: {source}")
        bindings[cap] = provider

    return bindings


def load_catalog(root):
    root = root.resolve()
    digests = {}
    host = read_manifest(root, HOST_CATALOG, digests)
    bindings = validate_host_catalog(root, host)
    application = host["application"]
    capabilities = host["capabilities"]
    catalog_id(application, "application id")
    component = read_manifest(root, Path("components") / application / "component.json", digests)
    fields(component, {"schema", "id", "version", "requires", "exclusive_resources"}, application)
    if component["id"] != application:
        raise ProjectError(f"component id must match catalog application {application}")
    release_version(component["version"], application)
    if not isinstance(component["requires"], dict):
        raise ProjectError(f"{application}.requires must map capability ids to contract majors")
    for cap, major in component["requires"].items():
        catalog_id(cap, "required capability")
        contract_major(major, cap)
        if cap not in capabilities or capabilities[cap]["major"] != major:
            raise ProjectError(f"incompatible required contract: {application} requires {cap} v{major}")
    claimed = strings(component["exclusive_resources"], "component exclusive_resources")
    if claimed.difference(host["exclusive_resources"]):
        raise ProjectError(f"{application} claims an unknown exclusive resource")
    return HostCatalog(host, component, bindings, digests)


def resolve(project, catalog):
    fields(project, {"schema", "name", "target", "components", "requires",
                     "providers", "claims"}, "project")
    if type(project["schema"]) is not int or project["schema"] != 1:
        raise ProjectError("expected project schema 1")
    if not isinstance(project["name"], str) or not re.fullmatch(
            r"[a-z][a-z0-9-]{0,47}", project["name"]):
        raise ProjectError("invalid project name")
    if project["target"] != TARGET:
        raise ProjectError(f"unsupported target: {project['target']}. Supported: {TARGET}")
    host, component = catalog.host, catalog.component
    application = component["id"]
    if strings(project["components"], "components") != {application}:
        raise ProjectError(f"unsupported component selection; expected {application}")
    required = component["requires"].keys() | strings(project["requires"], "requires")
    choices = project["providers"]
    if not isinstance(choices, dict) or choices.keys() - required:
        raise ProjectError("providers must map required capabilities to implementations")
    selected = {}
    for cap in sorted(required):
        available = [catalog.bindings[cap]] if cap in catalog.bindings else []
        if not available:
            raise ProjectError(f"unsatisfied capability: {cap} for target linux/x86_64")
        chosen = choices.get(cap, available[0])
        if chosen not in available:
            raise ProjectError(f"unsupported provider {chosen} for {cap}; available: {available}")
        selected[cap] = chosen
    claims = project["claims"]
    if not isinstance(claims, list):
        raise ProjectError("claims must be a list")
    owners = {}
    for claim in claims:
        fields(claim, {"resource", "owner"}, "claim")
        resource, owner = claim["resource"], claim["owner"]
        if resource not in host["exclusive_resources"] or not isinstance(owner, str) or not owner.strip():
            raise ProjectError(f"invalid resource claim: {claim}")
        if resource in owners:
            raise ProjectError(f"exclusive resource conflict: {resource}: {owners[resource]} / {owner}")
        owners[resource] = owner
    for resource in component["exclusive_resources"]:
        if owners.get(resource) != application:
            raise ProjectError(f"{application} requires an exclusive claim on {resource}")
    return {"providers": selected, "owners": owners,
            "components": {application: component["version"]},
            "provider_versions": {p: host["providers"][p]["version"] for p in selected.values()},
            "contract_majors": {cap: host["capabilities"][cap]["major"] for cap in selected}}


def encoded(value):
    return (json.dumps(value, indent=2, sort_keys=True, ensure_ascii=False) + "\n").encode()


def sha(data):
    return hashlib.sha256(data).hexdigest()


def file_hash(path):
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def tool_record(path, version_option="--version"):
    if not path:
        raise ProjectError("required host tool is missing; install GNU Make and GCC")
    path = Path(path).resolve()
    version = subprocess.check_output([path, version_option], text=True, env=build_env())
    return {"version": version.splitlines()[0], "sha256": file_hash(path)}


def build_env():
    # Ignore implicit make flags, compiler overrides and include paths from the shell.
    return {"PATH": os.environ.get("PATH", os.defpath), "LC_ALL": "C",
            "SOURCE_DATE_EPOCH": "315532800"}


def lock_data(project, result, metadata):
    if sys.platform != "linux" or platform.machine() != "x86_64":
        raise ProjectError("this backend requires a Linux x86_64 build host")
    gcc, make = shutil.which("gcc"), shutil.which("make")
    tools = {"gcc": tool_record(gcc), "make": tool_record(make),
             "python": tool_record(sys.executable)}
    triple = subprocess.check_output([gcc, "-dumpmachine"], text=True).strip()
    if not triple.startswith("x86_64-") or "linux" not in triple:
        raise ProjectError(f"compiler target mismatch: {triple}")
    files = sorted(p for p in SDK.rglob("*") if p.is_file() and
                   (p.suffix in {".c", ".h", ".mk"} or p.name == "Makefile"))
    if SDK / "Makefile" not in files:
        raise ProjectError("SDK Makefile is missing")
    sources = {str(p.relative_to(ROOT)): file_hash(p) for p in files}
    return {"format": 2, "project": project, "configuration_sha256": sha(encoded(project)),
            "metadata_sha256": metadata,
            "resolution": result, "tools": tools, "compiler_target": triple,
            "sources": sources, "cli_sha256": file_hash(Path(__file__))}


def publish(path, data):
    # Stage on the same filesystem for atomic replacement.
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as pending:
        temporary = Path(pending.name)
        try:
            pending.write(data)
            pending.flush()
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)


def make_sdk(target, *assignments):
    subprocess.run([shutil.which("make"), "-C", SDK, target, f"CC={shutil.which('gcc')}",
                    *assignments], env=build_env(), check=True)


def run(args, project=None):
    if project is None:
        project = json.loads(args.project.read_text(encoding="utf-8"), object_pairs_hook=unique_keys)
    catalog = load_catalog(ROOT)
    selection = resolve(project, catalog)
    lock = encoded(lock_data(project, selection, catalog.digests))
    out = args.out_dir.resolve()
    if out == SDK or SDK in out.parents:
        raise ProjectError("choose an output directory outside sdk/")
    out.mkdir(exist_ok=True, parents=True)
    import fcntl
    with tempfile.TemporaryDirectory(dir=out) as scratch, tempfile.TemporaryDirectory(dir="/tmp") as compiler_dir:
        with (out / ".xplat-build.lock").open("a") as gate:
            fcntl.flock(gate, fcntl.LOCK_EX)
            run_host_action(args, project, lock, out, Path(scratch), Path(compiler_dir))


def run_host_action(args, project, lock, out, scratch, compiler_dir):
    lock_path = out / "platform.lock"
    if args.locked and (not lock_path.is_file() or lock_path.read_bytes() != lock):
        raise ProjectError(f"lock missing or inputs changed: {lock_path}")
    if args.command != "configure":
        executable = compiler_dir / "host-demo"
        make_sdk("app", f"OUT={executable}")
        if not executable.is_file():
            raise ProjectError("SDK build did not emit host-demo")
        if args.command in {"test", "package"}:
            make_sdk("test")
            subprocess.run([executable], check=True, env=build_env())
        if args.command == "package":
            binary = executable.read_bytes()
            manifest = encoded({"format": 1, "name": project["name"], "target": TARGET,
                                "tests": "sdk test and host-demo exited 0",
                                "sha256": {"host-demo": sha(binary), "platform.lock": sha(lock)}})
            pending = Path(scratch) / "package.zip"
            with zipfile.ZipFile(pending, "w", compression=zipfile.ZIP_STORED) as archive:
                for name, data in [("host-demo", binary), ("platform.lock", lock),
                                   ("manifest.json", manifest)]:
                    entry = zipfile.ZipInfo(name, (1980, 1, 1, 0, 0, 0))
                    entry.create_system = 3
                    entry.external_attr = (0o100755 if name == "host-demo" else 0o100644) << 16
                    archive.writestr(entry, data)
            package = out / f"{project['name']}.zip"
            os.replace(pending, package)
            print(f"PACKAGE {package} SHA256 {file_hash(package)}")
        staged = scratch / "host-demo"
        shutil.copy2(executable, staged)
        os.replace(staged, out / "host-demo")
    publish(lock_path, lock)
    print(f"{args.command} OK: {out}")


def cross_build(args):
    out = (args.out_dir or ROOT / "build" / args.target).resolve()
    if args.target == "avr":
        port = ROOT / "ports/avr"
        names = [os.getenv("AVR_CC", "avr-gcc"), os.getenv("AVR_SIZE", "avr-size"),
                 os.getenv("AVR_OBJCOPY", "avr-objcopy")]
        artifacts = ("link-echo.elf", "link-echo.hex", "link-echo.map")
        assignments = []
    else:
        port = ROOT / "ports/g474"
        prefix = os.getenv("CROSS", "arm-none-eabi-")
        names = [prefix + name for name in ("gcc", "size", "objcopy")]
        artifacts = ("app.elf", "app.bin", "link.map")
        assignments = ["MODE=" + args.target.split("-", 1)[1]]
    missing = [name for name in ["make", *names] if not shutil.which(name)]
    if missing:
        raise ProjectError("cross-build missing tools: " + ", ".join(missing))
    out.mkdir(exist_ok=True, parents=True)
    # Run make in fresh staging so a compiler failure leaves the last good set intact.
    with tempfile.TemporaryDirectory(dir="/tmp") as temp, tempfile.TemporaryDirectory(dir=out) as local:
        subprocess.run(["make", "-C", port, "all", *assignments, f"BUILD={temp}"], check=True)
        for name in artifacts:
            shutil.copy2(Path(temp) / name, Path(local) / name)
        with (out / ".xplat-build.lock").open("a") as gate:
            import fcntl
            fcntl.flock(gate, fcntl.LOCK_EX)
            for name in artifacts:
                os.replace(Path(local) / name, out / name)
    print(f"cross-build {args.target} OK: {out}")


def project_action(args):
    if args.product:
        if any(getattr(args, field, None) for field in ("project", "target", "profile", "board", "revision", "runtime")):
            raise ProjectError("--product accepts no single-target or project overrides")
        from xplat_engine.cli import product_action
        return product_action(args, ROOT)
    project = None
    path = args.project
    if path is None:
        candidates = [Path.cwd() / name for name in ("project.json", "project.yaml", "project.yml")
                      if (Path.cwd() / name).is_file()]
        if len(candidates) > 1:
            raise ProjectError("multiple project manifests found; choose one with --project")
        path = next(iter(candidates), None)
    if path is not None:
        if path.suffix.lower() in (".yaml", ".yml"):
            from tools.composition import read_document
            project = read_document(path)
        else:
            project = json.loads(path.read_bytes(), object_pairs_hook=unique_keys)
        if isinstance(project, dict) and project.get("schema") == 2:
            if any(getattr(args, field, None) for field in ("board", "revision", "runtime")):
                raise ProjectError("composition targets do not accept --board, --revision or --runtime")
            from tools import composition_build
            composition_build.run(args, path.resolve(), ROOT)
            return
        if path.suffix.lower() in (".yaml", ".yml"):
            raise ProjectError("YAML projects require composition schema 2")
    if args.command == "simulate":
        raise ProjectError("simulate requires a composition project")
    if args.profile:
        raise ProjectError("--profile requires a schema 2 project")
    if args.target:
        if args.command not in ("configure", "build"):
            raise ProjectError("this action accepts --target only for schema 2 projects")
        from tools.locked_targets import locked_action
        locked_action(args)
        return
    if any(getattr(args, field, None) for field in ("board", "revision", "runtime")):
        raise ProjectError("board, revision and runtime selections require an explicit --target")
    if args.project is None and path is not None:
        args.out_dir = args.out_dir or path.parent / "build/host"
    args.project = path or ROOT / "examples/host.json"
    args.out_dir = args.out_dir or ROOT / "build/host"
    run(args, project)


def main(*, default_template="host"):
    engineering = ("resolve", "graph", "inspect", "hardware", "component", "verify")
    if sys.argv[1:2] and sys.argv[1] in engineering:
        from xplat_engine.cli import read_command
        return read_command(sys.argv[1], sys.argv[2:], ROOT)
    workspace_commands = ("init", "doctor", "target", "board")
    if len(sys.argv) > 1 and sys.argv[1] in workspace_commands:
        from tools import workspace
        return workspace.main(sys.argv[1:], default_template=default_template)
    if sys.argv[1:2] == ["resources"]:
        from tools import resources
        return resources.main(sys.argv[2:])
    if sys.argv[1:2] == ["registry"]:
        from tools import registry
        return registry.main(sys.argv[2:])
    targets = ("host", "avr", "g474-bare", "g474-freertos")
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
        host.add_argument("--profile", choices=("nano", "tiny", "standard", "advanced", "host"),
                          help="override the resource profile in a schema 2 project")
        if command in ("configure", "build"):
            host.add_argument("--runtime", action="store_true", help="select the streaming runtime application")
            host.add_argument("--board", help="require this board identity")
            host.add_argument("--revision", help="require this board contract revision")
    restore = commands.add_parser("restore", help="build from a detached target.lock")
    restore.add_argument("--lock", type=Path, required=True)
    restore.add_argument("--out-dir", type=Path)
    restore.add_argument("--target", choices=targets, help="require this build target")
    flash = commands.add_parser("flash", help="plan or execute a registered target flash")
    flash.add_argument("--target", required=True, choices=("avr", "g474-bare", "g474-freertos"))
    flash.add_argument("--runtime", action="store_true", help="require a streaming runtime application")
    flash.add_argument("--board", required=True)
    flash.add_argument("--revision", required=True)
    flash.add_argument("--from-dir", type=Path, required=True, help="output directory containing current/")
    flash.add_argument("--programmer", required=True)
    flash.add_argument("--device", required=True, help="explicit programmer selector")
    flash.add_argument("--execute", action="store_true", help="run the verified flash plan on the selected programmer")
    cross = commands.add_parser("cross-build", help="build an MCU reference image")
    cross.add_argument("target", choices=["avr", "g474-bare", "g474-freertos"])
    cross.add_argument("--out-dir", type=Path)
    args = parser.parse_args()
    try:
        if args.command == "flash":
            from tools.locked_targets import flash_action
            flash_action(args)
        elif args.command == "restore":
            from tools.locked_targets import locked_action
            locked_action(args)
        elif args.command == "cross-build":
            cross_build(args)
        else:
            project_action(args)
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
