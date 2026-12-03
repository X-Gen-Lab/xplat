#!/usr/bin/env python3
"""Configure, build, verify and package the Linux host reference target."""
import argparse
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
DEMO_CAPS = {"checksum.crc16", "host.console"}
HOST_PROVIDERS = {"checksum.crc16": ["crc.bitwise"], "host.console": ["libc.stdio"]}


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


def resolve(project):
    fields(project, {"schema", "name", "target", "components", "requires",
                     "providers", "claims"}, "project")
    if type(project["schema"]) is not int or project["schema"] != 1:
        raise ProjectError("expected project schema 1")
    if not isinstance(project["name"], str) or not re.fullmatch(
            r"[a-z][a-z0-9-]{0,47}", project["name"]):
        raise ProjectError("invalid project name")
    if project["target"] != TARGET:
        raise ProjectError(f"unsupported target: {project['target']}. Supported: {TARGET}")
    if strings(project["components"], "components") != {"frame.demo"}:
        raise ProjectError("unsupported component selection; expected frame.demo")
    required = DEMO_CAPS | strings(project["requires"], "requires")
    choices = project["providers"]
    if not isinstance(choices, dict) or choices.keys() - required:
        raise ProjectError("providers must map required capabilities to implementations")
    selected = {}
    for cap in sorted(required):
        available = HOST_PROVIDERS.get(cap, [])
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
        if resource != "stdio.stdout" or not isinstance(owner, str) or not owner.strip():
            raise ProjectError(f"invalid resource claim: {claim}")
        if resource in owners:
            raise ProjectError(f"exclusive resource conflict: {resource}: {owners[resource]} / {owner}")
        owners[resource] = owner
    if owners.get("stdio.stdout") != "frame.demo":
        raise ProjectError("frame.demo requires an exclusive claim on stdio.stdout")
    return {"providers": selected, "owners": owners}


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


def lock_data(project, result):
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
    return {"format": 1, "project": project, "configuration_sha256": sha(encoded(project)),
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


def run(args):
    project = json.loads(args.project.read_text(encoding="utf-8"), object_pairs_hook=unique_keys)
    selection = resolve(project)
    lock = encoded(lock_data(project, selection))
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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for command in ("configure", "build", "test", "package"):
        host = commands.add_parser(command)
        host.add_argument("--project", type=Path, default=ROOT / "examples/host.json")
        host.add_argument("--out-dir", type=Path, default=ROOT / "build/host")
        host.add_argument("--locked", action="store_true", help="require exact match with platform.lock")
    cross = commands.add_parser("cross-build", help="build an MCU reference image")
    cross.add_argument("target", choices=["avr", "g474-bare", "g474-freertos"])
    cross.add_argument("--out-dir", type=Path)
    args = parser.parse_args()
    try:
        if args.command == "cross-build":
            cross_build(args)
        else:
            run(args)
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
