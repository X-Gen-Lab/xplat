#!/usr/bin/env python3
"""Build one STM32Cube SDK group, enforcing image inventory and the declared observation level."""
import argparse
import json
import os
from pathlib import Path
import resource
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
if not __package__:
    sys.path[:0] = [str(ROOT), str(ROOT / "host/src")]

from engineering.ci.impact import compatibility, git
from engineering.ci.stm32_matrix import read
from xplat_engine.infrastructure.files import encoded, require, sha
from xplat_engine.model.sdk_manifest import read_catalog


def verify(row, report, revision):
    require(report["revision"] == revision and report["dirty"] is False, "uncommitted or different source revision")
    require(report["cases"].keys() == row["cases"].keys() and row["cases"], "empty or incomplete case inventory")
    for case, record in report["cases"].items():
        observed = case in row["models"]
        require(record["target"] == row["cases"][case] and record["sdk"] == row["sdk"],
                f"{case}: unexpected SDK or target")
        require(record["level"] == ("MODEL_VERIFIED" if observed else "BUILD_VERIFIED")
                and bool(record["observation"]) == observed, f"{case}: missing or misleading execution evidence")


def execute(row, out, cache, offline):
    sdk = row["sdk"]
    require(sha(encoded(read_catalog(ROOT)[sdk])) == row["digest"], "changed SDK release after planning")
    revision = git("rev-parse", "HEAD").decode().strip()
    require(revision == os.getenv("GITHUB_SHA", revision), "different source revision")
    require(not out.is_relative_to(ROOT), "write reports outside checkout")
    out.mkdir(parents=True, exist_ok=False)
    reports = out / "reports"
    reports.mkdir()
    env = dict(os.environ, XPLAT_SDK_HOME=str(out / "registry"), PYTHONDONTWRITEBYTECODE="1",
               PYTHONPATH=str(ROOT / "host/src"))
    metrics = {}

    def run(stage, *args):
        start = time.monotonic()
        before = resource.getrusage(resource.RUSAGE_CHILDREN)
        print(stage, flush=True)
        with (reports / (stage + ".log")).open("wb") as log:
            subprocess.run([sys.executable, *args], env=env, cwd=ROOT, check=True, stdout=log)
        after = resource.getrusage(resource.RUSAGE_CHILDREN)
        elapsed = time.monotonic() - start
        cpu = after.ru_utime + after.ru_stime - before.ru_utime - before.ru_stime
        metrics[stage] = dict(seconds=round(elapsed, 3), cpu_seconds=round(cpu, 3))

    run("install", "xplat.py", "sdk", "install", sdk, "--cache", cache, *(["--offline"] if offline else []))
    run("verify-sdk", "xplat.py", "sdk", "verify", sdk)
    run("hardware", "engineering/quality/check_stm32_hardware.py", "--sdk", sdk)
    run("matrix", "engineering/ci/stm32_matrix.py", "--models", "--out", out / "images", "--targets", *row["targets"])
    report = read(out / "images/matrix.json")
    verify(row, report, revision)
    (reports / "matrix.json").write_bytes(encoded(report))
    for project, name in row["devices"].items():
        file = (ROOT / project).resolve(strict=True)
        declared = {read(file)["target"]} | compatibility().get(project, set())
        require(file.is_relative_to(ROOT / "tests/device") and name in declared and name in row["targets"],
                "unplanned device project")
        model = name in read(file).get("tests", {})
        case = "device-" + file.parent.name + "-" + file.stem
        args = ["--project", file, "--target", name, "--out-dir", out / case]
        run(case, "xplat.py", "test" if model else "build", *args)
        run("verify-" + case, "xplat.py", "verify", *args, *(["--require-test"] if model else []))
        run("load-" + case, "engineering/ci/cortex_contracts.py", "--image", out / case / "current")
        if model:
            (reports / (case + ".json")).write_bytes((out / case / "current/test-result.json").read_bytes())
    if "offset" in row["cases"]:
        run("legacy-make", "engineering/ci/cortex_contracts.py", "--legacy-make")
        run("register-peers", "tests/device/peers/run.py", "--out", out / "peers")
        run("outcomes", "engineering/ci/cortex_contracts.py")
        boot = ROOT / "examples/hardware/g474-boot"
        run("boot", boot / "build.py", "--out", out / "boot")
        run("boot-handoff", boot / "package.py", "--products", out / "boot/products",
            "--output", out / "boot/development.zip")
        run("incremental", "engineering/ci/gnu_incremental.py", "--report", reports / "incremental.json")
        run("cube-owned", "engineering/ci/ci/replay-cube-project.py")
    if row["qemu"]:
        run("cortex-ports", "tests/device/cortex/run.py")
    require(not git("status", "--porcelain") and git("rev-parse", "HEAD").decode().strip() == revision,
            "checkout changed during CI")
    stats = dict(revision=revision, steps=metrics, sdk=sdk, offline=offline, plan=row)
    (reports / "metrics.json").write_bytes(encoded(stats))
    print(json.dumps(stats, indent=2))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--row", type=json.loads, required=True, help="one matrix.include entry from impact.py")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--cache", type=Path, required=True)
    parser.add_argument("--offline", action="store_true")
    args = parser.parse_args()
    execute(args.row, args.out.resolve(), args.cache.resolve(), args.offline)


if __name__ == "__main__":
    main()
