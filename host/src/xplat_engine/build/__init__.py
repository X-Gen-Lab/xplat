"""Configure a selected target or run a build transaction against its frozen plan."""
from contextlib import ExitStack
from pathlib import Path
import re
import shutil
import tempfile

from xplat_engine.backends.registry import load_backend
from xplat_engine.build.artifacts import output_lock, package, publish
from xplat_engine.build.frozen import engine_fingerprint, read_frozen, stage_plan
from xplat_engine.infrastructure.files import encoded, inventory, require, sha
from xplat_engine.infrastructure.toolchain import build_env
from xplat_engine.model.build import (
    GENERATED_METADATA, IMAGE_FORMAT, IR_FORMAT, LOCK_FORMAT, OUTPUT_LOCK, TEST_PROOF,
    BuildRequest, build_roots, check_budget, verify_input_digests,
)
from xplat_engine.model.manifest import read_object
from xplat_engine.resolver import resolve
from xplat_engine.verification.attempts import begin_test, complete_test, invalidate_test, revoke_test_outputs
from xplat_engine.verification.execution import execute_test
from xplat_engine.verification.executors.registry import load_executor
from xplat_engine.verification.images import inspect_bundle, tested_image


def run(args: BuildRequest, project_path, platform_root):
    project_path = Path(project_path)
    roots = {"project": project_path.parent.resolve(), "platform": Path(platform_root).resolve()}
    command = args.command
    execute = command in {"test", "simulate"}
    out = args.out_dir
    if out is None:
        try:
            selected = getattr(args, "target", None) or read_object(project_path).get("target")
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
        qualified = tested_image(out, project_path)[0] if command == "package" else None
        stage = Path(cleanup.enter_context(tempfile.TemporaryDirectory(dir=out)))
        if args.locked or (command != "configure" and (out / "platform.lock").exists()):
            plan, prior = read_frozen(out, args, roots["project"], project_path)
            paths = None
        else:
            plan, paths = resolve(project_path, roots["platform"], target=getattr(args, "target", None),
                                  profile=getattr(args, "profile", None))
            prior = None
        require(plan.get("format") == IR_FORMAT, f"backend requires a resolved {IR_FORMAT}")
        target = plan["target"]
        backend, backend_id = load_backend(plan["build"]["backend"])
        executor_name = plan["test"]["executor"]
        require(not execute or executor_name, f"no composition test executor for {target}")
        identities = {"build": backend_id}
        test_tool_identity = None
        if executor_name:
            executor, identities["test"] = load_executor(executor_name)
            test_tool_identity = executor.tool_identity
        env = dict(build_env(), TZ="UTC")
        ir_bytes = encoded(plan)
        header = {"format": LOCK_FORMAT, "plan_sha256": sha(ir_bytes), "inputs": plan["inputs"],
                  "engine": engine_fingerprint(), "plugins": identities}
        if prior is not None:
            for key, value in header.items():
                require(prior.get(key) == value, f"composition lock mismatch: {key}")
        roots = build_roots(plan, roots)
        staged, staged_roots = stage_plan(plan, paths, roots, stage, int(env["SOURCE_DATE_EPOCH"]))
        tools, header["tools"] = backend.probe(plan, env)
        if test_tool_identity is not None:
            header["tools"] = dict(header["tools"], executor=test_tool_identity(plan, env))
        if prior is not None:
            require(prior.get("tools") == header["tools"], "composition lock mismatch: tools")
        prepared, header["compiler_headers"] = backend.prepare(plan, stage, tools, env)
        require(encoded(plan) == ir_bytes, "backend changed the frozen build IR while preparing inputs")
        lock = encoded(header)
        require(prior is None or encoded(prior) == lock,
                "composition lock mismatch: compiler headers or lock contents")
        image = None
        if qualified is not None:
            image = stage / "image"
            image.mkdir()
            for member in qualified.iterdir():
                shutil.copy2(member, image)
            require(qualified.name == "image-" + sha(encoded(inventory(image))),
                    "tested generation changed while packaging")
            package(image, plan["name"])
            inspect_bundle(image)
        elif command != "configure":
            if plan["build"]["backend"] == "gnu" and plan["build"].get("source_sdk"):
                tools["cache_identity"] = sha(encoded({k: header[k] for k in ("engine", "plugins", "tools")}))
            image = backend.build(plan, stage, prepared, tools, env)
            require(image == stage / "image" and image.is_dir() and not image.is_symlink() and
                    all(p.is_file() and not p.is_symlink() for p in image.iterdir()),
                    "backend must publish regular files in stage/image")
            payloads = {p.name for p in image.iterdir()}
            require(not (payloads & (GENERATED_METADATA | {plan["name"] + ".zip"})) and
                    any((image / name).stat().st_size for name in payloads),
                    "backend must return a nonempty image payload with its own filename")
            usage = backend.inspect(plan, image, tools, env)
            require(encoded(plan) == ir_bytes, "backend changed the frozen build IR while creating an image")
            check_budget(plan, usage)
            (image / "resources.json").write_bytes(encoded(usage))
            if execute:
                result = execute_test(executor, plan, ir_bytes, image, roots["platform"], env,
                                      header["tools"].get("executor"))
                (image / "test-result.json").write_bytes(encoded(result))
            (image / "platform.lock").write_bytes(lock)
            (image / "build-ir.json").write_bytes(ir_bytes)
            (image / "composition.json").write_bytes(ir_bytes)
            (image / "manifest.json").write_bytes(encoded({"format": IMAGE_FORMAT, "files": inventory(image)}))
        verify_inputs = getattr(backend, "verify_inputs", None)
        if verify_inputs is not None:
            verify_inputs(plan, stage, prepared, tools, env)
            require(encoded(plan) == ir_bytes, "backend changed the frozen build IR while verifying inputs")
        verify_input_digests(staged, staged_roots, staged=True)
        verify_input_digests(plan["inputs"], roots)
        current_lock = out / "platform.lock"
        if not execute and current_lock.is_file() and current_lock.read_bytes() != lock:
            invalidate_test(proof)
        bundle = publish(out, stage, ir_bytes, lock, image)
        if execute:
            complete_test(proof, attempt, {"image": bundle.name})
    print(f"{command} {target} OK: {out / ('platform.lock' if command == 'configure' else 'current')}")
    return attempt["attempt"] if execute else None
