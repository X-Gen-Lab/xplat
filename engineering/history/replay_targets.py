#!/usr/bin/env python3
"""Rebuild target locks from a clean source copy and export hash-checked engineering artifacts."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[2]
TARGETS = ("host", "avr", "g474-bare", "g474-freertos")


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def source_copy(dest, runtime):
    dest.mkdir()
    for directory in ["sdk", "contracts", "components", "examples", "packages", "platform/ports/avr", "platform/ports/g474"]:
        shutil.copytree(ROOT / directory, dest / directory, ignore=shutil.ignore_patterns("build", "__pycache__"))
    if runtime:
        shutil.copytree(ROOT / "runtime", dest / "runtime", ignore=shutil.ignore_patterns("build", "__pycache__"))
    (dest / "tools").mkdir()
    (dest / "xplat_engine").mkdir()
    for path in ("engineering/history/locked_targets.py", "xplat.py", "host/src/xplat_engine/__init__.py", "host/src/xplat_engine/reference.py",
                 "host/src/xplat_engine/common.py", "host/src/xplat_engine/toolchain.py"):
        shutil.copy2(ROOT / path, dest / path)


def invoke(cli, cwd, *args):
    proc = subprocess.run([sys.executable, cli, *args], cwd=cwd, text=True,
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    if proc.returncode:
        raise SystemExit(proc.stdout or f"failed: {args}")
    return proc.stdout


def replay(target, runtime, clone, work, evidence, assets):
    name = target + ("-runtime" if runtime else "-demo")
    configure, restored = work / name / "first", work / name / "second build"
    extra = ["--runtime"] if runtime else []
    first = ROOT / "xplat.py"
    log = invoke(first, work, "configure", "--target", target, "--out-dir", configure, *extra)
    log += invoke(first, work, "build", "--target", target, "--locked", "--out-dir", configure, *extra)
    lock_path = configure / "target.lock"
    log += invoke(clone / "xplat.py", clone, "restore", "--lock", lock_path, "--out-dir", restored)
    lock = json.loads(lock_path.read_bytes())
    record = evidence / name
    record.mkdir(parents=True, exist_ok=True)
    assets = assets / name
    assets.mkdir(parents=True, exist_ok=True)
    digests = {}
    for artifact, expected in lock["artifacts"].items():
        left = configure / "current" / artifact
        right = restored / "current" / artifact
        if sha(left) != expected or sha(right) != expected:
            raise ValueError(f"artifact mismatch: {name}/{artifact}")
        shutil.copy2(right, assets / artifact)
        digests[artifact] = expected
    for path in ["target.lock", "build.log"]:
        shutil.copy2(restored / "current" / path, record / path)
    shutil.copy2(record / "target.lock", assets / "target.lock")
    if target != "host":
        programmer, device = (("atmelice_isp", "usb:TESTONLY") if target == "avr" else
                              ("stlink", "000000000000000000000001"))
        plan = invoke(clone / "xplat.py", work, "flash", "--target", target, *extra, "--board",
                      lock["identity"]["board"], "--revision", "contract-v1", "--programmer",
                      programmer, "--device", device, "--from-dir", restored)
        (record / "flash-plan.json").write_text(plan)
    (record / "replay.log").write_text(log + "MATCH: both independent builds match the recorded artifact digests.\n")
    return {"variant": name, "identity": lock["identity"], "lock_sha256": sha(lock_path), "artifacts": digests}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--evidence", required=True, type=Path)
    parser.add_argument("--assets", required=True, type=Path)
    parser.add_argument("--runtime", action="store_true", help="include the three XP-012 runtime applications")
    args = parser.parse_args()
    evidence, assets = args.evidence.resolve(), args.assets.resolve()
    rows = []
    with tempfile.TemporaryDirectory() as work:
        work = Path(work)
        clone = work / "fresh checkout"
        source_copy(clone, args.runtime)
        for target in TARGETS:
            rows.append(replay(target, False, clone, work, evidence, assets))
            if args.runtime and target != "g474-bare":
                rows.append(replay(target, True, clone, work, evidence, assets))
    report = json.dumps(rows, ensure_ascii=False, sort_keys=True, indent=2) + "\n"
    (evidence / "replay.json").write_text(report)
    print(f"{len(rows)} target/variant combinations matched; assets: {assets}; evidence: {evidence}")


if __name__ == "__main__":
    main()
