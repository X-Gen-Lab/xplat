"""Freeze and restore a build plan, verifying its physical and Python inputs."""
import json
import os
from pathlib import Path

from xplat_engine.infrastructure.files import file_hash, require, sha
from xplat_engine.model.build import IR_FORMAT, LOCK_FORMAT, input_path, read_json
from xplat_engine.model.manifest import unique_keys


def stage_plan(plan, paths, roots, stage, epoch):
    compile_files = set(plan["sources"]) | set(plan["headers"])
    needed = compile_files | set(plan["build"]["files"].values()) | set(plan["test"].get("files", {}).values())
    needed.update(plan.get("esp_idf", {}).get("files", []))
    archives = plan.get("archives")
    if archives:
        from xplat_engine.model.archive_inputs import archive_files, stage_archives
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
        require(key in needed and isinstance(content, str), f"unused or invalid generated input: {key}")
        dest = input_path(key, {"generated": stage / "generated"})
        require((dest.suffix in {".c", ".h"} or (dest.suffix == ".ld" and key == plan["build"]["files"].get("linker"))) and not dest.exists(), f"invalid generated input: {key}")
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(content.encode("utf-8"))
    staged_roots = {name: stage / name for name in ("project", "platform", "generated", "archive", "sdk")}
    staged = {}
    for key in sorted(needed):
        dest = input_path(key, staged_roots)
        require(dest.is_file(), f"missing staged IR input: {key}")
        os.utime(dest, (epoch, epoch))
        staged[key] = file_hash(dest)
    return staged, staged_roots


def engine_fingerprint():
    from importlib.machinery import SourceFileLoader
    from importlib.util import cache_from_source

    package = Path(__file__).resolve().parents[1]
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


def read_frozen(out, args, project_root, project_path):
    lock = out / "platform.lock"
    ir = out / "build-ir.json"
    require(lock.is_file(), "missing composition lock: configure this output first")
    recorded = read_json(lock)
    require(recorded.get("format") == LOCK_FORMAT and ir.is_file(),
            "unsupported composition lock: run configure to create a new build plan and lock")
    raw = ir.read_bytes()
    require(sha(raw) == recorded.get("plan_sha256"), "lock mismatch: frozen build IR digest")
    plan = json.loads(raw, object_pairs_hook=unique_keys)
    require(isinstance(plan, dict) and plan.get("format") == IR_FORMAT,
            "invalid frozen build IR")
    require(input_path(plan["project_file"], {"project": project_root}) == project_path.resolve(),
            "lock mismatch: requested project manifest")
    for key in ("target", "profile"):
        selected = getattr(args, key, None)
        require(selected is None or selected == plan[key], f"lock mismatch: requested {key}")
    return plan, recorded
