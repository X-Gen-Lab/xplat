#!/usr/bin/env python3
"""Exercise installed SDKs and real GNU tools on detached projects. Never turn a build into execution evidence."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

if __package__:
    from .cortex_contracts import check_image
else:
    from cortex_contracts import check_image

ROOT = Path(__file__).resolve().parents[2]
TARGETS = {path.stem: json.loads(path.read_text()) for path in sorted((ROOT / 'platform/targets').glob('*.json'))
           if json.loads(path.read_text()).get('source_sdk', {}).get('adapter') == 'stm32cube'}


def read(path):
    return json.loads(path.read_bytes())


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def exercise(cli, source, name, case, project, out, models):
    destination = out / case
    args = ["--target", name, "--project", project, "--out-dir", destination]
    test = models and name in read(source / project).get("tests", {})

    def run(*command):
        return subprocess.run([*cli, *command], cwd=source, check=True, stdout=subprocess.PIPE, text=True).stdout

    run("configure", *args)
    run("test" if test else "build", *args, "--locked")
    command = ["verify", *args]
    if test:
        command.append("--require-test")
    verified = json.loads(run(*command))
    image = destination / "current"
    check_image(image)
    plan, resources = read(image / "build-ir.json"), read(image / "resources.json")
    lock = read(image / "platform.lock")
    sdk = plan["build"]["source_sdk"]
    files = {f: digest(image / f) for f in ("app.elf", "app.hex", "app.bin", "link.map", "platform.lock", "resources.json")}
    if (not verified["verified"] or plan["target"] != name or sdk["id"] != TARGETS[name]["source_sdk"]["id"]
            or not all(verified["files"][f] == h for f, h in files.items())
            or not all(any(k.endswith(suffix) for k in plan["sources"]) for suffix in
                       (".s", ".cpp", "_hal_gpio.c", "_ll_gpio.c"))
            or resources["vector_base"] != plan["build"]["layout"]["origin"]
            or resources["stack_reservation_bytes"] != plan["build"]["layout"]["stack"]):
        raise ValueError(f"{case}: incomplete compiler, SDK or image evidence")
    return {"target": name, "part": plan["abi"]["part_id"], "board": plan["board"], "revision": plan["revision"],
            "sdk": sdk["id"], "sdk_sha256": sdk["identity"]["sha256"], "compiler": lock["tools"]["gcc"],
            "abi": plan["build"]["config"]["abi"], "runtime": plan["domain"], "files": files,
            "usage": {k: resources[k] for k in ("flash_bytes", "static_ram_bytes", "vector_base",
                                               "stack_reservation_bytes", "heap_reservation_bytes")},
            "observation": read(image / "test-result.json") if test else None,
            "level": "MODEL_VERIFIED" if test else "BUILD_VERIFIED"}


def scenarios(name, source):
    """Project and image coverage shared with the CI dependency selector."""
    domain = TARGETS[name]["domain"]
    project = {"freertos": "rtos-project.json", "bare": "project.json"}[domain]
    yield name, project
    for case in ("offset", "split-ram"):
        project = case + ".json"
        if name == read(source / project)["target"]:
            yield case, project


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--targets", nargs="+", choices=sorted(TARGETS), default=sorted(TARGETS))
    parser.add_argument("--out", required=True, type=Path, help="new output directory")
    parser.add_argument("--models", action="store_true", help="require every applicable Renode test")
    parser.add_argument("--cli", type=Path, help="installed xplat executable (default checkout entry)")
    args = parser.parse_args()
    cli = [args.cli.resolve()] if args.cli else [sys.executable, ROOT / "xplat.py"]
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    if not args.targets or len(set(args.targets)) != len(args.targets):
        parser.error("empty or duplicate matrix target")
    records = {}
    with tempfile.TemporaryDirectory() as temp:
        src = Path(temp) / "consumer"
        shutil.copytree(ROOT / "examples/stm32", src, ignore=shutil.ignore_patterns("build"))
        for name in args.targets:
            for case, project in scenarios(name, src):
                records[case] = exercise(cli, src, name, case, project, out, args.models)
                print(case, records[case]["level"], flush=True)
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    dirty = bool(subprocess.check_output(["git", "status", "--porcelain"], cwd=ROOT))
    evidence = {"revision": revision, "dirty": dirty, "hardware": "HARDWARE_NOT_EVALUATED", "cases": records}
    (out / "matrix.json").write_text(json.dumps(evidence, sort_keys=True, indent=2) + "\n")


if __name__ == "__main__":
    main()
