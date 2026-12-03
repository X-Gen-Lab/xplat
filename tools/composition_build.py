"""Compile the selected schema-2 sources and publish one complete generation."""
import fcntl
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile

import xplat
from tools.composition import resolve
from tools.locked_targets import fingerprint, identity, require


BACKEND = ("xplat.py", "tools/composition.py", "tools/composition_build.py", "tools/locked_targets.py")
STARTUP = "ports/g474/startup.c"
LINKER = "ports/g474/g474.ld"
ABI = {"host": [], "avr": ["-mmcu=atmega328p"],
       "g474-bare": ["-mcpu=cortex-m4", "-mthumb", "-mfpu=fpv4-sp-d16", "-mfloat-abi=softfp"]}
ZIP_EPOCH = (1980, 1, 1, 0, 0, 0)


def toolchain(target, env):
    names = {"gcc": "gcc"}
    if target == "avr":
        names = {"gcc": os.getenv("AVR_CC", "avr-gcc"), "objcopy": os.getenv("AVR_OBJCOPY", "avr-objcopy")}
    elif target == "g474-bare":
        prefix = os.getenv("CROSS", "arm-none-eabi-")
        names = {"gcc": prefix + "gcc", "objcopy": prefix + "objcopy"}
    tools = {}
    for key, name in names.items():
        found = shutil.which(name, path=env["PATH"])
        require(found, f"missing {key} executable: {name}")
        tools[key] = Path(found).resolve()

    gcc = tools["gcc"]
    triple = subprocess.check_output([gcc, "-dumpmachine"], text=True, env=env).strip()
    valid = {"host": triple.startswith("x86_64-") and "linux" in triple, "avr": triple == "avr",
             "g474-bare": triple == "arm-none-eabi"}
    require(valid[target], f"compiler target mismatch for {target}: {triple}")
    records = fingerprint(dict(tools, python=Path(sys.executable)), env)
    records["compiler_target"] = triple
    records["gcc_specs_sha256"] = xplat.sha(subprocess.check_output([gcc, "-dumpspecs"], env=env))
    libs = {"host": ["libgcc.a", "crt1.o", "crti.o", "crtbegin.o", "crtend.o", "crtn.o", "libc.so"],
            "avr": ["libgcc.a", "device-specs/specs-atmega328p", "crtatmega328p.o", "ldscripts/avr5.x",
                    "libatmega328p.a", "libc.a", "libm.a"], "g474-bare": ["libgcc.a"]}
    records["runtime_files"] = {}
    for lib in libs[target]:
        path = Path(subprocess.check_output([gcc, *ABI[target], "-print-file-name=" + lib],
                                            text=True, env=env).strip())
        require(path.is_absolute() and path.is_file(), f"missing compiler runtime input: {lib}")
        records["runtime_files"][lib] = xplat.file_hash(path)
    return tools, records


def stage_plan(plan, paths, stage, root, epoch):
    compile_files = set(plan["sources"]) | set(plan["headers"])
    require(compile_files <= plan["inputs"].keys(), "source or header missing from resolved inputs")
    for key, expected in plan["inputs"].items():
        relative = Path(key)
        require(not relative.is_absolute() and ".." not in relative.parts and
                relative.parts[0] in {"project", "platform"}, f"invalid resolved path: {key}")
        data = paths[key].read_bytes()
        require(xplat.sha(data) == expected, f"resolved input changed: {key}")
        if key in compile_files:
            dest = stage / relative
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(data)
            os.utime(dest, (epoch, epoch))
    sources = list(plan["sources"])
    support = {}
    if plan["target"] == "g474-bare":
        for name in (STARTUP, LINKER):
            data = (root / name).read_bytes()
            support[name] = xplat.sha(data)
            key = "platform/" + name
            if key in plan["inputs"]:
                require(plan["inputs"][key] == support[name], f"board input changed: {name}")
            dest = stage / key
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(data)
            os.utime(dest, (epoch, epoch))
        if "platform/" + STARTUP not in sources:
            sources.append("platform/" + STARTUP)
    return sources, support


def system_includes(gcc, flags, env, stage):
    probe = subprocess.run([gcc, *flags, "-E", "-v", "-x", "c", "-"], input="", cwd=stage,
                           text=True, capture_output=True, env=env, check=True)
    starts = "#include <...> search starts here:"
    ends = "End of search list."
    _, found, after = probe.stderr.partition(starts)
    require(found and ends in after, "cannot determine compiler system include roots")
    return [Path(line.strip()).resolve() for line in after.split(ends)[0].splitlines() if line.strip()]


def preprocess(stage, plan, sources, gcc, env):
    target = plan["target"]
    flags = [*ABI[target], "-std=c99", "-Os", "-ffunction-sections", "-fdata-sections"]
    if target == "avr":
        flags += ["-DF_CPU=16000000UL"]
    if target == "g474-bare":
        flags += ["-ffreestanding"]
        newlib = gcc.parent.parent / "include/newlib"
        if newlib.is_dir():
            flags += ["-isystem", str(newlib)]
    system = system_includes(gcc, flags, env, stage)
    public = sorted({str(Path(key).parent) for key in plan["headers"]})
    includes = ["-I" + name for name in public]
    allowed = {(stage / key).resolve() for key in [*sources, *plan["headers"]]}
    (stage / "obj").mkdir()
    headers = {}
    for index, source in enumerate(sources):
        dep = Path("obj") / f"{index}.d"
        argv = [gcc, *flags, *includes, "-E", "-MD", "-MT", "unit", "-MF", dep,
                source, "-o", f"obj/{index}.i"]
        subprocess.run(argv, cwd=stage, env=env, check=True)
        body = (stage / dep).read_text().replace("\\\n", " ").removeprefix("unit:")
        # GCC quotes spaces and hashes for Make and spells a literal dollar as $$.
        for token in re.findall(r"(?:\\.|[^\s\\])+", body):
            name = re.sub(r"\\([\s#])", r"\1", token).replace("$$", "$")
            path = (stage / name).resolve()
            if path in allowed:
                continue
            for number, base in enumerate(system):
                if path.is_relative_to(base):
                    key = f"system/{number}/{path.relative_to(base).as_posix()}"
                    if key not in headers:
                        headers[key] = xplat.file_hash(path)
                    break
            else:
                raise ValueError(f"undeclared compiler input: {name}")
    return flags, headers


def link_image(stage, target, sources, flags, tools, env):
    gcc = tools["gcc"]
    output = stage / "image"
    output.mkdir()
    objects = []
    for index in range(len(sources)):
        obj = f"obj/{index}.o"
        subprocess.run([gcc, *flags, "-c", f"obj/{index}.i", "-o", obj], cwd=stage, env=env, check=True)
        objects.append(obj)
    link = {"host": ["-no-pie"], "avr": [], "g474-bare": ["-nostdlib", "-Tplatform/" + LINKER]}[target]
    tail = ["-lgcc"] if target == "g474-bare" else []
    subprocess.run([gcc, *ABI[target], *link, *objects, "-Wl,--gc-sections,-Map,image/link.map",
                    *tail, "-o", "image/app.elf"], cwd=stage, env=env, check=True)
    if target == "avr":
        subprocess.run([tools["objcopy"], "-O", "ihex", "-R", ".eeprom", "app.elf", "app.hex"],
                       cwd=output, env=env, check=True)
    elif target == "g474-bare":
        subprocess.run([tools["objcopy"], "-O", "binary", "app.elf", "app.bin"],
                       cwd=output, env=env, check=True)
    return output


def inventory(directory):
    return {p.name: xplat.file_hash(p) for p in sorted(directory.iterdir())}


def package(image, name):
    require(name and name == Path(name).name, f"invalid package name: {name}")
    members = sorted(image.iterdir())
    with zipfile.ZipFile(image / (name + ".zip"), "w", compression=zipfile.ZIP_STORED) as archive:
        for member in members:
            item = zipfile.ZipInfo(member.name, ZIP_EPOCH)
            item.create_system = 3
            item.external_attr = (0o100755 if member.name == "app.elf" else 0o100644) << 16
            archive.writestr(item, member.read_bytes())


def publish(out, stage, plan, lock, image):
    # Aliases follow a single state pointer. Configure can advance the requested
    # plan while retaining the previous successful image.
    store = out / "generations"
    store.mkdir(exist_ok=True)
    state = stage / "state"
    state.mkdir()
    (state / "composition.json").write_bytes(plan)
    (state / "platform.lock").write_bytes(lock)
    previous = out / ".composition-state/current"
    bundle = previous.resolve() if previous.exists() else None
    if image is not None:
        files = inventory(image)
        bundle = store / ("image-" + xplat.sha(xplat.encoded(files)))
        if bundle.exists():
            require(inventory(bundle) == files, "published composition image is damaged")
        else:
            image.rename(bundle)
    if bundle:
        (state / "current").symlink_to(Path("..") / bundle.name)
    state_key = {"plan": xplat.sha(plan), "lock": xplat.sha(lock), "image": bundle.name if bundle else None}
    dest = store / ("state-" + xplat.sha(xplat.encoded(state_key)))
    if dest.exists():
        require((dest / "platform.lock").read_bytes() == lock and
                (dest / "composition.json").read_bytes() == plan and
                ((dest / "current").resolve() if (dest / "current").exists() else None) == bundle,
                "published composition state is damaged")
    else:
        state.rename(dest)
    for name in ("platform.lock", "composition.json", "current"):
        alias = out / name
        target = Path(".composition-state") / name
        if not os.path.lexists(alias):
            alias.symlink_to(target)
        else:
            require(alias.is_symlink() and alias.readlink() == target,
                    f"output already contains a different build layout: {alias}")
    pointer = stage / "next-state"
    pointer.symlink_to(Path("generations") / dest.name)
    os.replace(pointer, out / ".composition-state")


def run(args, project_path, platform_root):
    plan, paths = resolve(project_path, platform_root, target=getattr(args, "target", None),
                          profile=getattr(args, "profile", None))
    target = plan["target"]
    require(target in ABI, f"unsupported composition target: {target}")
    command = args.command
    require(command in {"configure", "build", "test", "package"}, f"unknown composition action: {command}")
    require(command != "test" or target == "host", f"no composition test executor for {target}")
    out = (args.out_dir or project_path.parent / "build" / target).resolve()
    out.mkdir(parents=True, exist_ok=True)
    with (out / ".xplat-build.lock").open("a") as gate, tempfile.TemporaryDirectory(dir=out) as scratch:
        fcntl.flock(gate, fcntl.LOCK_EX)
        stage = Path(scratch)
        env = dict(xplat.build_env(), TZ="UTC")
        sources, board_files = stage_plan(plan, paths, stage, platform_root, int(env["SOURCE_DATE_EPOCH"]))
        tools, records = toolchain(target, env)
        plan_bytes = xplat.encoded(plan)
        metadata = {"format": "xplat-composition-lock-v1", "plan_sha256": xplat.sha(plan_bytes),
                    "inputs": plan["inputs"], "board": identity(target)["board"], "board_support": board_files,
                    "tools": records, "backend": {key: xplat.file_hash(platform_root / key) for key in BACKEND}}
        prior = None
        if args.locked:
            locked = out / "platform.lock"
            require(locked.is_file(), "missing composition lock: configure this output first")
            prior = locked.read_bytes()
            recorded = json.loads(prior, object_pairs_hook=xplat.unique_keys)
            for key, value in metadata.items():
                require(isinstance(recorded, dict) and recorded.get(key) == value, f"composition lock mismatch: {key}")
        flags, metadata["compiler_headers"] = preprocess(stage, plan, sources, tools["gcc"], env)
        lock = xplat.encoded(metadata)
        require(prior is None or prior == lock, "composition lock mismatch: compiler headers or lock contents")
        image = None
        if command != "configure":
            image = link_image(stage, target, sources, flags, tools, env)
            if command == "test":
                subprocess.run([image / "app.elf"], cwd=stage, env=env, check=True)
            (image / "platform.lock").write_bytes(lock)
            (image / "composition.json").write_bytes(plan_bytes)
            (image / "manifest.json").write_bytes(xplat.encoded({"format": "xplat-composition-image-v1",
                                                                "files": inventory(image)}))
            if command == "package":
                package(image, plan["name"])
        publish(out, stage, plan_bytes, lock, image)
    print(f"{command} {target} OK: {out / ('platform.lock' if command == 'configure' else 'current')}")
