"""Rebuild the registered engineering images using isolated, digest-checked inputs."""
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import tarfile
import tempfile

if __package__ == "xplat_engine.sdk.tools":
    from .. import xplat
else:
    import xplat


TARGETS = {
    "host": ("linux-x86-64", "posix", "sdk", "x86_64", ("host-demo", "host.map")),
    "avr": ("atmega328p-16mhz-ref", "bare", "ports/avr", "avr", ("link-echo.elf", "link-echo.hex", "link-echo.map")),
    "g474-bare": ("nucleo-g474re", "bare", "ports/g474", "arm-none-eabi", ("app.elf", "app.bin", "link.map")),
    "g474-freertos": ("nucleo-g474re", "freertos", "ports/g474", "arm-none-eabi", ("app.elf", "app.bin", "link.map")),
}
KERNEL_PACKAGE = "packages/cache/FreeRTOS-Kernel-V11.1.0.tar.gz"
KERNEL_DIGEST = "31e570365bc3feb7fbbfa36b93cbc4e2da22f4d02801a1b1513b0f25594f1cea"
RUNTIME_OUTPUTS = {
    "host": ("linux-event-loop", "linux-event-loop.map"),
    "avr": ("avr.elf", "avr.hex", "avr.map"),
    "g474-freertos": ("g474.elf", "g474.bin", "g474.map"),
}
REVISION = "contract-v1"


def require(value, message):
    if not value:
        raise ValueError(message)


def identity(target, runtime=False):
    require(isinstance(target, str) and target in TARGETS, f"unregistered target: {target}")
    require(not runtime or target in RUNTIME_OUTPUTS, f"runtime adapter unavailable: {target}")
    board, execution, _, _, _ = TARGETS[target]
    return {"target": target, "board": board, "revision": REVISION,
            "execution": execution, "image": "app", "variant": "runtime" if runtime else "demo"}


def load(path):
    result = json.loads(path.read_bytes(), object_pairs_hook=xplat.unique_keys)
    require(isinstance(result, dict), f"expected JSON object: {path}")
    return result


def digest(data):
    return hashlib.sha256(data).hexdigest()


def checked(old, new, field):
    if old is not None and old.get(field) != new:
        raise ValueError(f"lock mismatch: {field}")


def selected_tools(target):
    names = {"make": "make", "gcc": "gcc"}
    if target == "avr":
        names.update(gcc=os.getenv("AVR_CC", "avr-gcc"), objcopy=os.getenv("AVR_OBJCOPY", "avr-objcopy"),
                     size=os.getenv("AVR_SIZE", "avr-size"))
    elif target != "host":
        prefix = os.getenv("CROSS", "arm-none-eabi-")
        names.update({key: prefix + key for key in ("gcc", "size", "objcopy")})
    found = {key: shutil.which(name) for key, name in names.items()}
    for key, resolved in found.items():
        require(resolved, f"missing {key} executable: {names[key]}")
    return {key: Path(value).resolve() for key, value in found.items()}


def run_text(argv, env):
    return subprocess.check_output(argv, env=env, text=True).strip()


def fingerprint(tools, env):
    compiler = tools["gcc"]
    result = {}
    for key, path in tools.items():
        result[key] = {"version": run_text([path, "--version"], env).splitlines()[0],
                       "sha256": xplat.file_hash(path)}
    for key in ("cc1", "as", "ld", "collect2"):
        name = run_text([compiler, "-print-prog-name=" + key], env)
        location = shutil.which(name, path=env["PATH"])
        require(location, f"missing compiler helper: {key} ({name})")
        result[key] = {"sha256": xplat.file_hash(Path(location))}
    return result


def stage_inputs(target, stage, runtime):
    root = xplat.ROOT
    files = [root / "sdk/Makefile"]
    for directory in ("sdk/src", "sdk/include", "sdk/examples"):
        files.extend(p for p in (root / directory).rglob("*") if p.suffix in {".c", ".h"})
    if target != "host":
        port = root / TARGETS[target][2]
        files.extend(p for p in port.iterdir() if p.name == "Makefile" or p.suffix in {".c", ".h", ".ld", ".mk"})
    if runtime:
        files.append(root / "runtime/Makefile")
        for contract in ("core", "time", "io", "device", "execution"):
            files.extend((root / "contracts" / contract).glob("*.h"))
        backend = {"host": "linux", "avr": "avr", "g474-freertos": "g474"}[target]
        for directory in ("common", backend):
            files.extend(p for p in (root / "runtime" / directory).glob("*") if p.suffix in {".c", ".h"})
    records = {}
    for path in sorted(files):
        rel = path.relative_to(root)
        dest = stage / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        data = path.read_bytes()
        dest.write_bytes(data)
        records[rel.as_posix()] = digest(data)
    for module in ("xplat.py", "tools/locked_targets.py"):
        records[module] = xplat.file_hash(root / module)
    return records


def stage_kernel(dest):
    archive = xplat.ROOT / KERNEL_PACKAGE
    require(xplat.file_hash(archive) == KERNEL_DIGEST, "FreeRTOS kernel archive digest mismatch")
    override = os.environ.get("KERNEL")
    override_root = (xplat.ROOT / "ports/g474" / override).resolve() if override else None
    count = 0
    with tarfile.open(archive) as bundle:
        for member in bundle:
            parts = Path(member.name).parts
            rel = Path(*parts[1:])
            allowed = (str(rel) in {"tasks.c", "list.c"} or
                       (rel.parts[:1] == ("include",) and rel.suffix == ".h") or
                       (rel.parts[:3] == ("portable", "GCC", "ARM_CM4F") and rel.suffix in (".c", ".h")))
            if not member.isfile() or not allowed:
                continue
            require(not rel.is_absolute() and ".." not in rel.parts, "invalid path in kernel archive")
            data = bundle.extractfile(member).read()
            if override_root is not None:
                require((override_root / rel).read_bytes() == data, f"external kernel differs from pin: {rel}")
            path = dest / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
            count += 1
    require(count and (dest / "tasks.c").is_file(), "incomplete FreeRTOS archive")


def include_flags(target, port, compiler):
    if target not in ("g474-bare", "g474-freertos"):
        return []
    raw = shlex.split(os.getenv("CPPFLAGS", ""))
    dirs = []
    while raw:
        arg = raw.pop(0)
        require(arg.startswith("-I"), "locked CPPFLAGS accepts include directories (-I) only")
        name = arg[2:] if arg != "-I" else (raw.pop(0) if raw else "")
        require(name and Path(name).is_dir(), f"missing include directory: {name}")
        dirs.append(Path(name).resolve())
    inferred = compiler.parent.parent / "include/newlib"
    if not dirs and inferred.is_dir():
        dirs = [inferred]
    flags = []
    for n, directory in enumerate(dirs):
        local = f"external/include-{n}"
        # Copy the tree once. Preprocessor line markers record every header actually read.
        shutil.copytree(directory, port / local)
        flags.append("-I" + local)
    return flags


def capture_compiler_inputs(port, build, compiler):
    records = {}
    toolroot = compiler.parent.parent
    def track(raw):
        path = Path(raw)
        if not path.is_absolute():
            if raw.startswith("external/"):
                records[raw] = xplat.file_hash(port / path)
            return
        actual = path.resolve()
        if actual.is_file():
            name = ("toolchain/" + actual.relative_to(toolroot).as_posix()
                    if actual.is_relative_to(toolroot) else actual.as_posix())
            records[name] = xplat.file_hash(actual)

    for unit in build.glob("*.i"):
        for match in re.finditer(r'^# [0-9]+ "([^"]+)"', unit.read_text(errors="replace"), re.MULTILINE):
            track(match.group(1))
    map_path, = build.glob("*.map")
    for match in re.finditer(r"^LOAD (.+)$", map_path.read_text(errors="replace"), re.MULTILINE):
        track(match.group(1))
    return records


def build_image(target, stage, tools, env, runtime):
    port = stage / ("runtime" if runtime else TARGETS[target][2])
    # Avoid expanding user-supplied paths through make. The disposable working directory has a safe name.
    aliases = stage / "bin"
    aliases.mkdir()
    for key, path in tools.items():
        (aliases / ("xplat-" + key)).symlink_to(path)
    env = dict(env, PATH=str(aliases) + os.pathsep + env["PATH"])
    common = ["xplat-make", "--no-print-directory"]
    if runtime:
        backend = "g474" if target == "g474-freertos" else target
        cmd = [*common, backend, "BUILD=build", "EXTRA_CFLAGS=-save-temps=obj",
               "CPPFLAGS=" + " ".join(include_flags(target, port, tools["gcc"])), "KERNEL=kernel",
               "HOST_CC=xplat-gcc", "ARM_CC=xplat-gcc", "AVR_CC=xplat-gcc",
               "ARM_OBJCOPY=xplat-objcopy", "AVR_OBJCOPY=xplat-objcopy"]
    elif target == "host":
        cmd = [*common, "app", "CC=xplat-gcc", "CFLAGS=-Os -save-temps=obj",
               "OUT=build/host-demo", "LDFLAGS=-Wl,-Map,build/host.map"]
    elif target == "avr":
        cmd = [*common, "all", "AVR_CC=xplat-gcc", "AVR_OBJCOPY=xplat-objcopy",
               "AVR_SIZE=xplat-size", "EXTRA_CFLAGS=-save-temps=obj", "BUILD=build"]
    else:
        flags = ["-save-temps=obj", *include_flags(target, port, tools["gcc"])]
        cmd = [*common, "all", "CROSS=xplat-", "MODE=" + TARGETS[target][1],
               "CPPFLAGS=" + " ".join(flags), "BUILD=build", "KERNEL=kernel"]
    output = subprocess.run(cmd, cwd=port, env=env, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    if output.returncode:
        raise ValueError(f"build failed ({output.returncode})\n{output.stdout}")
    build = port / "build"
    require(any(build.glob("*.i")), "compiler did not retain preprocessed translation units")
    artifacts = {}
    for name in (RUNTIME_OUTPUTS[target] if runtime else TARGETS[target][4]):
        artifact = build / name
        require(artifact.is_file() and artifact.stat().st_size, f"missing build output: {name}")
        artifacts[name] = xplat.file_hash(artifact)
    return build, artifacts, capture_compiler_inputs(port, build, tools["gcc"]), output.stdout


def target_lock(target, project, prior, stage, runtime):
    board = identity(target, runtime)
    checked(prior, board, "identity")
    tools = selected_tools(target)
    env = xplat.build_env()
    triple = run_text([tools["gcc"], "-dumpmachine"], env)
    expect = TARGETS[target][3]
    require((triple.startswith("x86_64-") and "linux" in triple) if target == "host" else triple == expect,
            f"compiler target mismatch for {target}: {triple}")
    sources = stage_inputs(target, stage, runtime)
    config = {}
    if target == "host" and not runtime:
        catalog = xplat.load_catalog(xplat.ROOT)
        config = {"project": project, "resolution": xplat.resolve(project, catalog)}
        sources.update(catalog.digests)
    if target == "g474-freertos":
        stage_kernel(stage / ("runtime/kernel" if runtime else "ports/g474/kernel"))
        sources[KERNEL_PACKAGE] = KERNEL_DIGEST
    lock = {"format": "xplat-target-lock-v1", "identity": board, "configuration": config,
            "sources": sources, "compiler_target": triple, "tools": fingerprint(tools, env)}
    for key, value in lock.items():
        checked(prior, value, key)
    build, artifacts, dependencies, log = build_image(target, stage, tools, env, runtime)
    lock.update(compiler_inputs=dependencies, artifacts=artifacts)
    checked(prior, dependencies, "compiler_inputs")
    checked(prior, artifacts, "artifacts")
    require(prior is None or prior == lock, "unknown or incompatible lock fields")
    return lock, build, log


def publish_bundle(out, lock, build, log):
    lock_bytes = xplat.encoded(lock)
    name = digest(lock_bytes)
    generations = out / "generations"
    generations.mkdir(exist_ok=True)
    dest = generations / name
    if dest.exists():
        require((dest / "target.lock").read_bytes() == lock_bytes and
                all(xplat.file_hash(dest / n) == v for n, v in lock["artifacts"].items()),
                "published generation is damaged")
    else:
        with tempfile.TemporaryDirectory(dir=generations) as local:
            pending = Path(local) / "complete"
            pending.mkdir()
            for artifact in lock["artifacts"]:
                shutil.copy2(build / artifact, pending / artifact)
            (pending / "target.lock").write_bytes(lock_bytes)
            (pending / "build.log").write_text(log)
            pending.rename(dest)
    with tempfile.TemporaryDirectory(dir=out) as local:
        link = Path(local) / "current"
        link.symlink_to(Path("generations") / name)
        os.replace(link, out / "current")


def locked_action(args):
    out = (args.out_dir or xplat.ROOT / "build/targets" / (args.target or "restored")).resolve()
    out.mkdir(parents=True, exist_ok=True)
    with (out / ".xplat-build.lock").open("a") as gate, tempfile.TemporaryDirectory(dir="/tmp") as stage:
        fcntl.flock(gate, fcntl.LOCK_EX)
        source_lock = getattr(args, "lock", None)
        if getattr(args, "locked", False):
            source_lock = out / "target.lock"
        prior = load(source_lock) if source_lock else None
        if prior is not None:
            require(prior.get("format") == "xplat-target-lock-v1" and isinstance(prior.get("identity"), dict),
                    "expected xplat target lock v1")
        target = args.target or prior["identity"].get("target")
        runtime = getattr(args, "runtime", False) or bool(prior and prior["identity"].get("variant") == "runtime")
        board = identity(target, runtime)
        for field in ("board", "revision"):
            selected = getattr(args, field, None)
            require(selected is None or selected == board[field], f"incompatible {field}: {selected}")
        project_path = getattr(args, "project", None)
        require(not project_path or (target == "host" and not runtime), "--project is only used by the Host target")
        project = None
        if target == "host" and not runtime:
            if prior and not project_path:
                config = prior.get("configuration")
                require(isinstance(config, dict) and "project" in config, "lock is missing Host project")
                project = config["project"]
            else:
                project = load(project_path or xplat.ROOT / "examples/host.json")
        lock, build, log = target_lock(target, project, prior, Path(stage), runtime)
        if args.command == "configure":
            xplat.publish(out / "target.lock", xplat.encoded(lock))
            result = out / "target.lock"
        else:
            publish_bundle(out, lock, build, log)
            result = out / "current"
        print(f"{args.command} {target} OK: {result}")


def flash_action(args):
    expected = identity(args.target, args.runtime)
    require(args.board == expected["board"] and args.revision == REVISION, "board/revision mismatch")
    out = args.from_dir.resolve(strict=True)
    bundle = (out / "current").resolve(strict=True)
    require(bundle.parent == out / "generations", "current points outside generations directory")
    raw_lock = (bundle / "target.lock").read_bytes()
    require(digest(raw_lock) == bundle.name, "published lock digest differs from generation id")
    lock = json.loads(raw_lock, object_pairs_hook=xplat.unique_keys)
    require(lock.get("format") == "xplat-target-lock-v1" and lock.get("identity") == expected,
            "published target identity mismatch")
    device = args.device
    require(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:/-]{0,127}", device), "invalid programmer selector")
    if args.target == "avr":
        require(args.programmer in {"usbasp", "atmelice_isp"}, "unsupported AVR ISP programmer")
        require(device.startswith("usb"), "AVR ISP requires an explicit USB selector")
        image = "avr.hex" if args.runtime else "link-echo.hex"
        cmd = ["avrdude", "-p", "m328p", "-c", args.programmer, "-P", device,
               "-U", f"flash:w:{image}:i"]
    else:
        require(args.programmer == "stlink" and re.fullmatch(r"[0-9a-fA-F]{8,48}", device),
                "G474 requires stlink and its hexadecimal probe serial")
        image = "g474.elf" if args.runtime else "app.elf"
        cmd = ["openocd", "-f", "interface/stlink.cfg", "-c", "adapter serial " + device,
               "-f", "target/stm32g4x.cfg", "-c", f"program {image} verify reset exit"]
    artifact = bundle / image
    actual = xplat.file_hash(artifact)
    require(lock.get("artifacts", {}).get(image) == actual, f"published image digest mismatch: {image}")
    print(json.dumps({"identity": expected, "cwd": str(bundle), "argv": cmd, "sha256": actual,
                      "execute": args.execute}, ensure_ascii=False, indent=2), flush=True)
    if args.execute:
        subprocess.run(cmd, cwd=bundle, check=True)
