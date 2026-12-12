#!/usr/bin/env python3
"""Run a clean external ESP consumer for every planned IDF target and audit the image sets."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
if not __package__:
    sys.path[:0] = [str(ROOT), str(ROOT / "host/src")]

from engineering.release.release_matrix import digest, document, encoded, require
from xplat_engine.model.build import verify_input_digests
from xplat_engine.verification.images import inspect_bundle, tested_image


CHIPS = ("esp32", "esp32s3", "esp32c3", "esp32c6", "esp32s2", "esp32c2", "esp32h2", "esp32c5", "esp32p4")
MODELS = {"esp32", "esp32s3", "esp32c3"}
PROJECTS = {"family": "examples/native/esp-family", "gateway": "products/esp-robot-gateway"}


def targets(project):
    if project == "gateway":
        yield "host", "host", "host.json"
    for chip in CHIPS:
        yield chip + ("-idf55" if chip == "esp32s3" else "-idf"), (
            "model" if chip in MODELS else "build"), "project.json"


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT, text=True).strip()


def record(directory, project, target, level):
    image = (directory / "current").resolve(strict=True)
    bundle = inspect_bundle(image)
    lock, ir, usage = (bundle[key] for key in ("lock", "ir", "resources"))
    files = {**bundle["manifest"]["files"], "manifest.json": digest(image / "manifest.json")}
    require(ir["target"] == target and digest(directory / "platform.lock") == files["platform.lock"],
            f"{target}: mismatched lock or target")
    verify_input_digests(lock["inputs"], {"platform": ROOT, "project": project.parent})
    require(lock["engine"] and all(digest(ROOT / path) == expected for path, expected in lock["engine"].items()),
            f"{target}: engine changed")
    if level != "build":
        tested, report, _ = tested_image(directory)
        require(tested.resolve() == image and report["level"] == level, f"{target}: stale execution")
    else:
        require("test-result.json" not in files, f"{target}: unexpected execution receipt")
    if level != "host":
        required = {"sdkconfig", "flash-plan.json", "bootloader.bin", "app.bin", "app.elf",
                    "link.map", "partition-table.bin", "flasher_args.json"}
        require(required <= files.keys(), f"{target}: missing firmware")
        compiler = lock["compiler_headers"]
        require(sorted(ir["sources"]) == sorted(compiler["source_units"]) and
                compiler["configuration"] == files["sdkconfig"], f"{target}: units or configuration changed")
        flash = document((image / "flash-plan.json").read_bytes())
        require(flash["chip"] == compiler["sdk_target"] == ir["build"]["config"]["board"] and
                all(files.get(row["file"]) == row["sha256"] for row in flash["images"]),
                f"{target}: inconsistent flash images")
    return dict(target=target, board=ir.get("board"), revision=ir.get("revision"),
                module=ir.get("hardware", {}).get("module", {}).get("id"),
                configuration=files.get("sdkconfig", files["build-ir.json"]),
                sdk=lock["tools"].get("sdk", {}).get("commit"), compiler=lock["tools"]["gcc" if level == "host" else "cc"],
                toolchain=lock["tools"].get("sdk_toolchain"), level=level, files=files,
                usage={key: value for key, value in usage.items() if key != "sections"})


def run(out, name, cli, resume):
    revision = {"commit": git("rev-parse", "HEAD"), "tree": git("rev-parse", "HEAD^{tree}"), "project": name}
    require(not git("status", "--porcelain"), "use a clean worktree")
    source = ROOT / PROJECTS[name]
    external = out / "consumer"
    status = out / "matrix.json"
    if resume:
        previous = document(status.read_bytes())
        require(previous["source"] == revision, "refusing to mix revisions")
    else:
        out.mkdir(parents=True, exist_ok=False)
        shutil.copytree(source, external, ignore=shutil.ignore_patterns("build", "__pycache__"))
        previous = {}
    env = dict(os.environ, IDF_COMPONENT_MANAGER="0", PIP_NO_INDEX="1", PYTHONDONTWRITEBYTECODE="1")
    matrix = dict(source=revision, images={}, failures={})
    for target, level, manifest in targets(name):
        directory = out / target
        project = external / manifest
        print(f"{target} {level}", flush=True)
        try:
            if target not in previous.get("images", {}):
                command = cli + ["build" if level == "build" else "test", "--project", str(project),
                                 "--out-dir", str(directory), "--target", target]
                with (out / (target + ".log")).open("ab") as log:
                    subprocess.run(command, cwd=external, env=env, check=True, stdout=log, stderr=subprocess.STDOUT)
            row = record(directory, project, target, level)
            prior = previous.get("images", {}).get(target)
            require(not prior or prior == row, f"{target}: artifact identity changed on resume")
            verify_input_digests(inspect_bundle(directory / "current")["lock"]["inputs"],
                                 {"platform": ROOT, "project": source})
            matrix["images"][target] = row
            print(f"{target} PASS {row['files']['app.elf']}", flush=True)
        except (OSError, ValueError, subprocess.CalledProcessError) as error:
            matrix["failures"][target] = str(error)
            print(f"{target} FAIL {error}", file=sys.stderr, flush=True)
        temp = status.with_suffix(".tmp")
        temp.write_bytes(encoded(matrix))
        temp.replace(status)
    require(not matrix["failures"], f"failed targets: {sorted(matrix['failures'])}")
    if name == "gateway":
        report = subprocess.check_output([sys.executable, source / "tests/shared.py", "--complete",
                                          *(out / target / "current" for target in matrix["images"])], env=env)
        (out / "shared.json").write_bytes(encoded(document(report)))
    require(not git("status", "--porcelain") and revision["commit"] == git("rev-parse", "HEAD"),
            "source changed during qualification")
    print("matrix SHA256", sha256(status.read_bytes()).hexdigest())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--project", choices=tuple(PROJECTS), default="gateway")
    parser.add_argument("--cli", type=Path, help="installed xplat executable instead of the checkout entry point")
    parser.add_argument("--resume", action="store_true", help="verify existing successes, retry failures")
    args = parser.parse_args()
    run(args.out.resolve(), args.project, [str(args.cli.absolute())] if args.cli else
        [sys.executable, str(ROOT / "xplat.py")], args.resume)
