"""Freeze resolved inputs, execute a registered backend and publish an image atomically."""
from contextlib import ExitStack
import json
import os
from pathlib import Path, PurePosixPath
import re
import tempfile
import zipfile

from .common import (begin_test, build_env, complete_test, encoded, file_hash, file_lock,
                     invalidate_test, read_test_proof, require, revoke_test_outputs, sha)
from .manifest import read_document, unique_keys
from .resolver import resolve
from .backends import plugin
from .executors import validate_report


ZIP_EPOCH = (1980, 1, 1, 0, 0, 0)
LOCK_FORMAT = "xplat-build-lock-v2"
IMAGE_FORMAT = "xplat-build-image-v2"
TEST_PROOF = ".xplat-tested-image.json"
OUTPUT_LOCK = ".xplat-build.lock"
GENERATED_METADATA = {"manifest.json", "build-ir.json", "composition.json", "platform.lock",
                      "resources.json", "test-result.json"}


def read_json(path):
    value = json.loads(path.read_bytes(), object_pairs_hook=unique_keys)
    require(isinstance(value, dict), f"expected an object in {path.name}")
    return value


def input_path(key, roots):
    require(isinstance(key, str), "invalid IR input key")
    path = PurePosixPath(key)
    require(len(path.parts) >= 2 and path.parts[0] in roots and
            ".." not in path.parts and key == path.as_posix() and "\\" not in key,
            f"invalid IR input key: {key}")
    root = roots[path.parts[0]]
    resolved = root.joinpath(*path.parts[1:]).resolve()
    require(resolved.is_relative_to(root), f"lock input escapes its root: {key}")
    return resolved


def stage_plan(plan, paths, roots, stage, epoch):
    compile_files = set(plan["sources"]) | set(plan["headers"])
    needed = compile_files | set(plan["build"]["files"].values()) | set(plan["test"].get("files", {}).values())
    archives = plan.get("archives")
    if archives:
        from xplat_engine.archive_inputs import archive_files, stage_archives
        needed.update(archive_files(plan))
    for key, expected in plan["inputs"].items():
        path = input_path(key, roots)
        if paths is not None:
            require(path == paths[key].resolve(), f"resolved path does not match input key: {key}")
        require(path.is_file(), f"missing lock input: {key}")
        data = path.read_bytes()
        require(sha(data) == expected, f"lock input digest changed: {key}; run configure to accept this input")
        if key in needed:
            dest = stage / key
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(data)
            os.utime(dest, (epoch, epoch))
    if archives:
        stage_archives(plan, stage)
    for key, content in plan.get("generated", {}).items():
        require(key in compile_files and isinstance(content, str), f"unused or invalid generated input: {key}")
        dest = input_path(key, {"generated": stage / "generated"})
        require(dest.suffix in {".c", ".h"} and not dest.exists(), f"invalid generated input: {key}")
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(content.encode("utf-8"))
    staged_roots = {name: stage / name for name in ("project", "platform", "generated", "archive")}
    for key in sorted(needed):
        dest = input_path(key, staged_roots)
        require(dest.is_file(), f"missing staged IR input: {key}")
        os.utime(dest, (epoch, epoch))


def engine_fingerprint():
    from importlib.machinery import SourceFileLoader
    from importlib.util import cache_from_source

    package = Path(__file__).resolve().parent
    identity = {}
    for path in sorted(package.rglob("*.py")):
        member = path.relative_to(package)
        if "_platform" in member.parts:
            continue
        source = path.read_bytes()
        if Path(cache_from_source(str(path))).is_file():
            name = ".".join(("xplat_engine", *member.with_suffix("").parts))
            loader = SourceFileLoader(name, str(path))
            require(loader.get_code(name) == loader.source_to_code(source, str(path)),
                    f"engine bytecode cache differs from installed source: {member}; rebuild the Python cache")
        identity["host/src/xplat_engine/" + member.as_posix()] = sha(source)
    return identity


def inventory(directory):
    return {p.name: file_hash(p) for p in sorted(directory.iterdir())}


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
    (state / "build-ir.json").write_bytes(plan)
    (state / "composition.json").symlink_to("build-ir.json")
    (state / "platform.lock").write_bytes(lock)
    previous = out / ".composition-state/current"
    bundle = previous.resolve() if previous.exists() else None
    if image is not None:
        files = inventory(image)
        bundle = store / ("image-" + sha(encoded(files)))
        if bundle.exists():
            require(inventory(bundle) == files, "published composition image is damaged")
        else:
            image.rename(bundle)
    if bundle:
        (state / "current").symlink_to(Path("..") / bundle.name)
    state_key = {"plan": sha(plan), "lock": sha(lock), "image": bundle.name if bundle else None}
    dest = store / ("state-" + sha(encoded(state_key)))
    if dest.exists():
        require((dest / "platform.lock").read_bytes() == lock and
                (dest / "composition.json").read_bytes() == plan and
                ((dest / "current").resolve() if (dest / "current").exists() else None) == bundle,
                "published composition state is damaged")
    else:
        state.rename(dest)
    for name in ("platform.lock", "build-ir.json", "composition.json", "current"):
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
    return bundle


def output_lock(out, *, shared=False):
    return file_lock(out / OUTPUT_LOCK, shared=shared)


def tested_image(out, owner=None):
    """Read the current qualification while the caller holds this output's lock."""
    entry = read_test_proof(out / TEST_PROOF, owner)
    generation = entry.get("image", "")
    require(isinstance(generation, str) and re.fullmatch(r"image-[a-f0-9]{64}", generation),
            "invalid tested image identity")
    image = out / "generations" / generation
    require(image.is_dir() and not image.is_symlink(), "missing tested image generation")
    verified = inspect_bundle(image)
    require(generation == "image-" + sha(encoded(inventory(image))), "tested image generation differs")
    require(file_hash(out / "platform.lock") == file_hash(image / "platform.lock"),
            "tested image belongs to a different lock")
    require(file_hash(out / "build-ir.json") == verified["lock"]["plan_sha256"],
            "tested image belongs to a different build IR")
    report = read_json(image / "test-result.json")
    validate_report(report, plan=verified["ir"], require_status=True)
    return image, report, entry["attempt"]


def read_frozen(out, args, project_root, project_path):
    lock = out / "platform.lock"
    ir = out / "build-ir.json"
    require(lock.is_file(), "missing composition lock: configure this output first")
    recorded = read_json(lock)
    require(recorded.get("format") == LOCK_FORMAT and ir.is_file(),
            "unsupported composition lock: run configure to migrate to Build IR v1")
    raw = ir.read_bytes()
    require(sha(raw) == recorded.get("plan_sha256"), "lock mismatch: frozen build IR digest")
    plan = json.loads(raw, object_pairs_hook=unique_keys)
    require(isinstance(plan, dict) and plan.get("format") == "xplat-build-ir-v1",
            "invalid frozen build IR")
    require(input_path(plan["project_file"], {"project": project_root}) == project_path.resolve(),
            "lock mismatch: requested project manifest")
    for key in ("target", "profile"):
        selected = getattr(args, key, None)
        require(selected is None or selected == plan[key], f"lock mismatch: requested {key}")
    return plan, recorded


def check_budget(plan, usage):
    for check in plan.get("checks", []):
        require(check == "no_heap", f"unknown postlink check: {check}")
        symbols = usage.get("heap_symbols")
        require(isinstance(symbols, list), "backend cannot verify the required no_heap policy")
        require(not symbols, f"no_heap: linked heap symbols: {', '.join(symbols)}")
    for key, limit in plan.get("budget", {}).items():
        require(key in {"flash_bytes", "static_ram_bytes"} and type(limit) is int and limit >= 0,
                f"invalid resource budget: {key}")
        measured = usage.get(key)
        require(type(measured) is int and measured >= 0, f"backend cannot measure required budget {key}")
        require(measured <= limit,
                f"{plan['target']} {key}: measured {measured} bytes exceeds budget {limit}")


def inspect_bundle(path):
    """Verify the selected image, its frozen IR, lock and resource report before reporting them."""
    manifest_path = path / "manifest.json"
    require(manifest_path.is_file() and not manifest_path.is_symlink(), "missing or invalid image manifest")
    manifest = read_json(manifest_path)
    require(manifest.get("format") == IMAGE_FORMAT and isinstance(manifest.get("files"), dict),
            "unrecognized composition image inventory")
    files = manifest["files"]
    require({"platform.lock", "build-ir.json", "composition.json", "resources.json"} <= files.keys(),
            "incomplete composition image inventory")
    for name, digest in files.items():
        require(isinstance(name, str) and Path(name).name == name and name != "manifest.json"
                and not (path / name).is_symlink() and (path / name).is_file(),
                f"missing or invalid image member: {name}")
        require(file_hash(path / name) == digest, f"image member digest mismatch: {name}")
    require(any(name not in GENERATED_METADATA and (path / name).stat().st_size for name in files),
            "composition image contains no payload")
    ir = read_json(path / "build-ir.json")
    lock = read_json(path / "platform.lock")
    require(ir.get("format") == "xplat-build-ir-v1" and lock.get("format") == LOCK_FORMAT and
            lock.get("plan_sha256") == files["build-ir.json"] == files["composition.json"] and
            lock.get("inputs") == ir.get("inputs"), "image lock or IR digest mismatch")
    expected = set(files) | {"manifest.json"}
    extras = {p.name for p in path.iterdir()} - expected
    if extras:
        name = ir["name"] + ".zip"
        require(extras == {name} and not (path / name).is_symlink(), "untracked files in composition image")
        with zipfile.ZipFile(path / name) as package_file:
            require(sorted(package_file.namelist()) == sorted(expected), "composition ZIP member mismatch")
            for member in expected:
                require(sha(package_file.read(member)) == file_hash(path / member),
                        f"composition ZIP digest mismatch: {member}")
    usage = read_json(path / "resources.json")
    check_budget(ir, usage)
    if "test-result.json" in files:
        validate_report(read_json(path / "test-result.json"))
    return {"ir": ir, "resources": usage, "manifest": manifest, "lock": lock}


def run(args, project_path, platform_root):
    project_path = Path(project_path)
    roots = {"project": project_path.parent.resolve(), "platform": Path(platform_root).resolve()}
    command = args.command
    execute = command in {"test", "simulate"}
    out = args.out_dir
    if out is None:
        try:
            selected = getattr(args, "target", None) or read_document(project_path).get("target")
            require(isinstance(selected, str) and re.fullmatch(r"[a-z][a-z0-9._-]*", selected),
                    "invalid default output target")
        except (OSError, ValueError):
            if execute:
                revoke_test_outputs(project_path, None, TEST_PROOF, OUTPUT_LOCK)
            raise
        out = roots["project"] / "build" / selected
    out = Path(out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    require(command in {"configure", "build", "test", "simulate", "package"}, f"unknown composition action: {command}")
    with output_lock(out), ExitStack() as cleanup:
        proof = out / TEST_PROOF
        attempt = begin_test(proof, project_path) if execute else None
        stage = Path(cleanup.enter_context(tempfile.TemporaryDirectory(dir=out)))
        if args.locked or (command != "configure" and (out / "platform.lock").exists()):
            plan, prior = read_frozen(out, args, roots["project"], project_path)
            paths = None
        else:
            plan, paths = resolve(project_path, roots["platform"], target=getattr(args, "target", None),
                                  profile=getattr(args, "profile", None))
            prior = None
        require(plan.get("format") == "xplat-build-ir-v1", "backend requires a resolved Build IR v1")
        target = plan["target"]
        backend, backend_id = plugin("backends", plan["build"]["backend"])
        executor_name = plan["test"]["executor"]
        require(not execute or executor_name, f"no composition test executor for {target}")
        identities = {"build": backend_id}
        test_tool_identity = None
        if executor_name:
            executor, identities["test"] = plugin("executors", executor_name)
            test_tool_identity = getattr(executor, "tool_identity", None)
        env = dict(build_env(), TZ="UTC")
        ir_bytes = encoded(plan)
        header = {"format": LOCK_FORMAT, "plan_sha256": sha(ir_bytes), "inputs": plan["inputs"],
                  "engine": engine_fingerprint(), "plugins": identities}
        if prior is not None:
            for key, value in header.items():
                require(prior.get(key) == value, f"composition lock mismatch: {key}")
        stage_plan(plan, paths, roots, stage, int(env["SOURCE_DATE_EPOCH"]))
        tools, header["tools"] = backend.probe(plan, env)
        if test_tool_identity is not None:
            header["tools"] = dict(header["tools"], executor=test_tool_identity(plan, env))
        if prior is not None:
            require(prior.get("tools") == header["tools"], "composition lock mismatch: tools")
        prepared, header["compiler_headers"] = backend.prepare(plan, stage, tools, env)
        lock = encoded(header)
        require(prior is None or encoded(prior) == lock,
                "composition lock mismatch: compiler headers or lock contents")
        image = None
        if command != "configure":
            image = backend.build(plan, stage, prepared, tools, env)
            require(image == stage / "image" and image.is_dir() and not image.is_symlink() and
                    all(p.is_file() and not p.is_symlink() for p in image.iterdir()),
                    "backend must publish regular files in stage/image")
            payloads = {p.name for p in image.iterdir()}
            require(not (payloads & (GENERATED_METADATA | {plan["name"] + ".zip"})) and
                    any((image / name).stat().st_size for name in payloads),
                    "backend must return a nonempty image payload with its own filename")
            usage = backend.inspect(plan, image, tools, env)
            check_budget(plan, usage)
            (image / "resources.json").write_bytes(encoded(usage))
            if execute:
                before = inventory(image)
                result = getattr(executor, "execute", executor)(plan, image, roots["platform"], env)
                require(encoded(plan) == ir_bytes, "executor changed the frozen build IR")
                validate_report(result, plan=plan, require_status=True)
                if test_tool_identity is not None:
                    require(test_tool_identity(plan, env) == header["tools"]["executor"],
                            "executor tools changed during the test")
                require(all(p.is_file() and not p.is_symlink() for p in image.iterdir()) and
                        inventory(image) == before, "executor changed the tested image")
                for key in plan["test"].get("files", {}).values():
                    path = stage / key
                    require(path.is_file() and not path.is_symlink() and file_hash(path) == plan["inputs"][key],
                            f"executor changed a staged test input: {key}")
                (image / "test-result.json").write_bytes(encoded(result))
            (image / "platform.lock").write_bytes(lock)
            (image / "build-ir.json").write_bytes(ir_bytes)
            (image / "composition.json").write_bytes(ir_bytes)
            (image / "manifest.json").write_bytes(encoded({"format": IMAGE_FORMAT, "files": inventory(image)}))
            if command == "package":
                package(image, plan["name"])
        verify_inputs = getattr(backend, "verify_inputs", None)
        if verify_inputs is not None:
            verify_inputs(plan, stage, prepared, tools, env)
        current_lock = out / "platform.lock"
        if not execute and current_lock.is_file() and current_lock.read_bytes() != lock:
            invalidate_test(proof)
        bundle = publish(out, stage, ir_bytes, lock, image)
        if execute:
            complete_test(proof, attempt, {"image": bundle.name})
    print(f"{command} {target} OK: {out / ('platform.lock' if command == 'configure' else 'current')}")
    return attempt["attempt"] if execute else None
