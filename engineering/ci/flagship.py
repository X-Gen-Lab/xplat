#!/usr/bin/env python3
"""Run one isolated ESP-IDF 5.5.6 builder, or assemble and verify both builders' outputs."""
import argparse
import os
from pathlib import Path
import re
import subprocess
import sys
import time
import venv

ROOT = Path(__file__).resolve().parents[2]
if not __package__:
    sys.path[:0] = [str(ROOT), str(ROOT / "host/src")]

from engineering.release.esp_consumers import RUNTIME, runtime_marker
from engineering.release.esp_delivery import assemble, gateway_archive, managed_members, verify
from engineering.release.esp_matrix import PROJECTS, checkout_id, git
from engineering.release.release_layout import Source
from engineering.release.release_matrix import digest, document, encoded, require
from xplat_engine.verification.images import tested_image


STEPS = ("setup", "gateway", "family", "component", "managed", "runtime", "product", "joint")
PRODUCT = ROOT / PROJECTS["gateway"] / "tests"
QUALITY = ROOT / "engineering/quality"


def prepare(src, out, args, run):
    """Install the builder's own released wheel and the independently pinned YAML wheel."""
    wheel = args.wheel.resolve(strict=True)
    require(wheel.name == src.layout.wheel, "unexpected XPlat wheel")
    lock = src.blob("engineering/ci/ci/esp-idf-python312-ubuntu24.txt").decode()
    expected = re.search(r"^PyYAML==\S+ --hash=sha256:([a-f0-9]{64}) ", lock, re.M)
    require(expected and digest(args.pyyaml) == expected[1], "different YAML dependency")
    venv.EnvBuilder(with_pip=False).create(out / "venv")
    python = out / "venv/bin/python"
    run("install", [os.getenv("XPLAT_PACKAGING_PYTHON", sys.executable), "-I", "-m", "pip", "--python",
                    python, "install", "--no-index", "--no-deps", wheel, args.pyyaml.resolve()])
    run("doctor", [out / "venv/bin/xplat", "doctor", "--project", ROOT / PROJECTS["family"] / "project.json"])
    return {"wheel": digest(wheel), "pyyaml": expected[1]}


def runtime(src, out, cli, run):
    rows = {}
    project = ROOT / "examples/native/esp-runtime/project.json"
    for target, cores in RUNTIME.items():
        directory = out / "runtime" / target
        args = ["--project", project, "--target", target, "--out-dir", directory]
        run("runtime-" + target, [cli, "test", *args])
        run("verify-" + target, [cli, "verify", "--require-test", *args])
        image, report, _ = tested_image(directory)
        runtime_marker(report, cores)
        rows[target] = {"test": report, "files": document((image / "manifest.json").read_bytes())["files"]}
    (out / "runtime/result.json").write_bytes(encoded({"commit": src.commit, "images": rows}))


def build(src, args):
    out = args.out.resolve()
    require(not out.is_relative_to(ROOT), "build outside the checkout")
    cli = out / "venv/bin/xplat"
    stages = args.steps or STEPS
    context = {"commit": src.commit, "tree": git("rev-parse", "HEAD^{tree}"), "checkout": checkout_id()}
    if "setup" in stages:
        out.mkdir(parents=True, exist_ok=False)
        for path in ("home", "tmp", "logs"):
            (out / path).mkdir()
        (out / "source.json").write_bytes(encoded(context))
    require(document((out / "source.json").read_bytes()) == context, "cannot mix builders or revisions")
    env = dict(os.environ, HOME=str(out / "home"), TMPDIR=str(out / "tmp"), XDG_DATA_HOME=str(out / "home/data"),
               XDG_CACHE_HOME=str(out / "home/cache"), PIP_NO_INDEX="1", PIP_NO_CACHE_DIR="1", PYTHONNOUSERSITE="1",
               PYTHONDONTWRITEBYTECODE="1", CCACHE_DISABLE="1", IDF_COMPONENT_MANAGER="0",
               PIP_CONFIG_FILE=os.devnull, TZ="UTC", SOURCE_DATE_EPOCH=str(src.epoch))
    for name in ("PYTHONPATH", "XPLAT_ROOT"):
        env.pop(name, None)

    def run(name, command):
        log = out / "logs" / (name + ".log")
        print(name, "->", log, flush=True)
        with log.open("wb") as stream:
            subprocess.run(command, cwd=out, env=env, check=True, stdout=stream, stderr=subprocess.STDOUT)

    python = sys.executable
    revision = ["--revision", src.commit]
    for step in stages:
        marker = out / (step + ".json")
        require(not marker.exists(), "already completed: " + step)
        start = time.monotonic_ns()
        info = {}
        if step == "setup":
            managed_members(src, {"managed-qr": args.qr.resolve(), "managed-touch": args.touch.resolve()})
            info = prepare(src, out, args, run)
        elif step in PROJECTS:
            call = [python, ROOT / "engineering/release/esp_matrix.py", "--project", step, "--out", out / step,
                    "--cli", cli]
            run(step, call + (["--resume"] if (out / step / "matrix.json").is_file() else []))
        elif step == "component":
            run(step, [python, QUALITY / "check_idf_sdk.py", *revision, "--out", out / step])
        elif step == "managed":
            run(step, [python, QUALITY / "check_managed_idf.py", *revision, "--out", out / step, "--xplat", cli,
                       "--qr", args.qr.resolve(), "--touch", args.touch.resolve()])
        elif step == "runtime":
            runtime(src, out, cli, run)
        elif step == "product":
            run(step, [python, PRODUCT / "product.py", *revision, "--work", out / step])
        elif step == "joint":
            package = gateway_archive(out, src.layout.version)
            run(step, [python, PRODUCT / "joint.py", "--archive", package, "--sha256", digest(package),
                       "--rom", args.rom.resolve(strict=True)])
        require(not git("status", "--porcelain") and git("rev-parse", "HEAD") == src.commit,
                "source changed during " + step)
        marker.write_bytes(encoded({**context, "step": step, "elapsed_ns": time.monotonic_ns() - start, **info}))


def pair(src, args):
    work = args.out.resolve()
    work.mkdir(parents=True, exist_ok=False)
    sides = (args.first.resolve(), args.second.resolve())
    receipts = []
    for side in sides:
        stages = {}
        source = document((side / "source.json").read_bytes())
        require(source["commit"] == src.commit and source["tree"] == git("rev-parse", "HEAD^{tree}"),
                "wrong builder revision")
        for project in PROJECTS:
            provenance = document((side / project / "builds.json").read_bytes())
            require(provenance["checkout"] == source["checkout"], "matrix from a different checkout")
        product = document((side / "product/evidence.json").read_bytes())
        require(product["source"] == src.commit and product["tree"] == source["tree"] and
                product.get("published_intact") is True and product["negative_lock"] != product["lock"] and
                product["restored_source"] == digest(PRODUCT.parent / "linux/main.c"),
                "missing product failure and recovery evidence")
        require(sorted(int(name[:2]) for name in product["checks"]) == list(range(1, 14)), "missing product operation")
        for name, check in product["checks"].items():
            negative = int(name[:2]) in (6, 7, 8, 10, 11)
            require(Path(name).name == name and (check["exit"] != 0) == negative and
                    (not negative or check["error"]) and
                    check["log_sha256"] == digest(side / "product/logs" / (name + ".log")),
                    "product result differs: " + name)
        for step in STEPS:
            event = document((side / (step + ".json")).read_bytes())
            require(event["step"] == step and all(event[k] == v for k, v in source.items()) and event["elapsed_ns"] > 0,
                    "wrong or missing stage: " + step)
            stages[step] = event
        require(len({row["checkout"] for row in stages.values()}) == 1, "mixed builder stages")
        receipts.append(stages)
    require(receipts[0]["setup"]["checkout"] != receipts[1]["setup"]["checkout"] and
            receipts[0]["setup"]["wheel"] == receipts[1]["setup"]["wheel"], "different wheel or same checkout")
    caches = {"managed-qr": args.qr.resolve(), "managed-touch": args.touch.resolve()}
    sums = []
    for name, own, peer in (("A", *sides), ("B", *reversed(sides))):
        gateway = gateway_archive(own, src.layout.version)
        expected = document((own / "product/evidence.json").read_bytes())["sha256"]
        sums.append(assemble(src, own, peer, gateway, expected, caches, work / name))
    require(sums[0] == sums[1], "delivery archives differ")
    for member in (work / "A").iterdir():
        other = work / "B" / member.name
        require(not member.samefile(other) and digest(member) == digest(other), "asset drift: " + member.name)
    verify(src, work / "A", sums[1])
    (work / "comparison.json").write_bytes(encoded({"commit": src.commit, "builders": receipts, "sums": sums,
        "scope": "Two workspaces on one Linux host. Tool inputs shared. No physical qualification."}))
    print("Verified two ESP deliveries", sums[0])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="operation", required=True)
    for command, options in (("build", ("wheel", "pyyaml", "rom")), ("pair", ("first", "second"))):
        sub = commands.add_parser(command)
        sub.add_argument("--revision", required=True)
        for name in ("out", "qr", "touch", *options):
            sub.add_argument("--" + name, required=True, type=Path)
        if command == "build":
            sub.add_argument("--steps", nargs="+", choices=STEPS, help="ordered phases for CPU scheduling")
    args = parser.parse_args()
    require(not git("status", "--porcelain") and git("rev-parse", "HEAD") == args.revision,
            "specify the full HEAD of a clean checkout")
    (build if args.operation == "build" else pair)(Source(args.revision), args)


if __name__ == "__main__":
    main()
