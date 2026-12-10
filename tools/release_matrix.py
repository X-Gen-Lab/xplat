#!/usr/bin/env python3
"""Build the release matrix from external projects and execute every required image."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[1]
# This is the release verification matrix. Target registration is in hardware packages.
TARGETS = (
    ("host", "host", "communication", "host", "app.elf"),
    ("avr", "tiny", "communication", "model", "app.hex"),
    ("g474-freertos", "standard", "communication", "model", "app.bin"),
    ("g474-bare", "standard", "hardware/dual-uart", "model", "app.bin"),
    ("at89s52", "nano", "8051", "model", "app.ihx"),
)
RISCV = ("ch32v203", "tiny", "riscv", "model", "app.bin")


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def require(condition, message):
    if not condition:
        raise ValueError(message)


NATIVE = {"esp32s3-idf": ("native/esp32s3", "app.bin"), "zephyr-native": ("native/zephyr", "app.elf")}
RECORDS = ("test-result.json", "build-ir.json", "platform.lock", "resources.json")


def encoded(value):
    return (json.dumps(value, indent=2, sort_keys=True) + "\n").encode()


def _write_native_receipt(target, current, destination, revision):
    plan = json.loads((current / "build-ir.json").read_bytes())
    lock = json.loads((current / "platform.lock").read_bytes())
    report = json.loads((current / "test-result.json").read_bytes())
    require(target in NATIVE and plan["target"] == target and plan["build"]["backend"] == "native",
            "incorrect native target")
    require(report["level"] == "model" and report["exit_code"] == 0, "native model did not complete")
    require(lock["plan_sha256"] == digest(current / "build-ir.json"), "native lock does not bind Build IR")
    files = {p.name: digest(p) for p in sorted(current.iterdir()) if p.is_file()}
    manifest = json.loads((current / "manifest.json").read_bytes())["files"]
    require(NATIVE[target][1] in manifest and all(files.get(k) == v for k, v in manifest.items()),
            "native artifacts disagree with build manifest")
    row = {"source_revision": revision, "board": plan["board"], "revision": plan["revision"],
           "image": plan["image"], "execution": "model", "artifact_sha256": files}
    if destination.exists():
        raise ValueError(f"native receipt already exists: {destination}")
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=destination.parent, prefix=".native-receipt-") as private:
        stage = Path(private) / "receipt"
        stage.mkdir()
        for name in RECORDS:
            raw = (current / name).read_bytes()
            require(sha256(raw).hexdigest() == files[name], "native record changed during capture: " + name)
            (stage / name).write_bytes(raw)
        (stage / "receipt.json").write_bytes(encoded(row))
        stage.rename(destination)


def capture_native(target, current, destination):
    """Execute the selected Git revision and optionally compare an earlier native build."""
    require(target in NATIVE, "unknown native release target")
    require(not destination.exists(), f"native receipt already exists: {destination}")
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    env = {k: v for k, v in os.environ.items() if k not in {"PYTHONPATH", "XPLAT_ROOT"}}
    with tempfile.TemporaryDirectory(prefix="xplat-native-release-") as tmp:
        checkout = Path(tmp) / "checkout"
        subprocess.run(["git", "clone", "-q", "--no-local", "--no-checkout", ROOT, checkout], check=True, env=env)
        subprocess.run(["git", "checkout", "-q", "--detach", revision], cwd=checkout, check=True, env=env)
        consumer = Path(tmp) / "consumer"
        shutil.copytree(checkout / "examples" / NATIVE[target][0], consumer)
        out = consumer / "out"
        args = ["--project", consumer / "project.json", "--out-dir", out, "--target", target]
        cli = [sys.executable, checkout / "xplat.py"]
        subprocess.run([*cli, "configure", *args], cwd=consumer, env=env, check=True)
        subprocess.run([*cli, "simulate", "--locked", *args], cwd=consumer, env=env, check=True)
        produced = out / "current"
        if current is not None:
            def inventory(directory):
                return {p.name: digest(p) for p in directory.iterdir() if p.is_file()}
            require(inventory(current) == inventory(produced), f"{target}: reference differs from fresh native run")
        _write_native_receipt(target, produced, destination, revision)


def run(out, riscv=False, native=None):
    out.mkdir(parents=True, exist_ok=True)
    matrix = {}
    common = {}
    with tempfile.TemporaryDirectory(prefix="xplat-product-consumer-") as work:
        temp = Path(work)
        for target, profile, example, level, firmware in (*TARGETS, *((RISCV,) if riscv else ())):
            consumer = temp / target
            shutil.copytree(ROOT / "examples" / example, consumer, ignore=shutil.ignore_patterns("build", "__pycache__"))
            dest = temp / "artifacts" / target
            args = ["--project", consumer / "project.json", "--target", target, "--profile", profile, "--out-dir", dest]
            cli = [sys.executable, ROOT / "xplat.py"]
            subprocess.run([*cli, "configure", *args], check=True, cwd=consumer)
            subprocess.run([*cli, "build", *args, "--locked"], check=True, cwd=consumer)
            current = dest / "current"
            files = {p.name: digest(p) for p in sorted(current.iterdir()) if p.is_file()}
            required = {firmware, "platform.lock", "build-ir.json", "resources.json", "link.map", "manifest.json"}
            require(required <= files.keys(), f"{target} missing required output {sorted(required - files.keys())}")
            ir = json.loads((current / "build-ir.json").read_bytes())
            lock = json.loads((current / "platform.lock").read_bytes())
            require(ir["target"] == target and ir["profile"] == profile and lock["plan_sha256"] == files["build-ir.json"],
                    f"{target}: incorrect target/profile or IR/lock binding")
            if example == "communication":
                app_sources = {key: ir["inputs"][key] for key in ir["sources"] if key.startswith("project/")}
                require(app_sources, f"{target}: no consumer communication source")
                if not common:
                    common = app_sources
                require(common == app_sources, f"{target}: communication sources diverged")
            action = "test" if level == "host" else "simulate"
            subprocess.run([*cli, action, *args, "--locked"], check=True, cwd=consumer)
            current = dest / "current"
            report = json.loads((current / "test-result.json").read_bytes())
            require(report.get("level") == level, f"{target}: expected {level} execution, received {report}")
            for name in required - {"manifest.json"}:
                require(files[name] == digest(current / name), f"{target}: model used different inputs or firmware for {name}")
            result = out / target
            result.mkdir(exist_ok=True)
            files["test-result.json"] = digest(current / "test-result.json")
            for name in RECORDS:
                shutil.copyfile(current / name, result / name)
            matrix[target] = {"board": ir["board"], "revision": ir["revision"], "image": ir["image"],
                              "execution": level, "artifact_sha256": files}
    if native is not None:
        revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
        for target in NATIVE:
            source = native / target
            require({p.name for p in source.iterdir()} == {"receipt.json", *RECORDS}, "incomplete native evidence")
            row = json.loads((source / "receipt.json").read_bytes())
            require(row["source_revision"] == revision, f"{target}: native run belongs to a different commit")
            dest = out / target
            dest.mkdir()
            for name in RECORDS:
                require(digest(source / name) == row["artifact_sha256"][name], f"{target}: changed native record {name}")
                shutil.copyfile(source / name, dest / name)
            matrix[target] = row
    inventory = {"format": "xplat-software-matrix-v1", "physical_runs": 0,
                 "shared_communication_sources": common, "targets": matrix}
    with tempfile.NamedTemporaryFile(dir=out, prefix=".inventory-", delete=False) as tmp:
        temp_result = Path(tmp.name)
        tmp.write((json.dumps(inventory, indent=2, sort_keys=True) + "\n").encode())
    temp_result.replace(out / "inventory.json")
    return inventory


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--native-evidence", type=Path)
    parser.add_argument("--capture-native", choices=sorted(NATIVE), help="rebuild and run the native target from HEAD")
    parser.add_argument("--current", type=Path, help="optional previous native output to compare against the fresh run")
    parser.add_argument("--with-ch32", action="store_true", help="also exercise the documented RV32 CPU/memory model")
    args = parser.parse_args()
    try:
        if args.capture_native:
            capture_native(args.capture_native, args.current, args.out)
            sys.exit(0)
        validated = run(args.out, args.with_ch32, args.native_evidence)
        print("Qualified software configurations:", ", ".join(validated["targets"]))
    except (ValueError, OSError, subprocess.SubprocessError) as error:
        sys.exit(f"Matrix failed: {error}")
