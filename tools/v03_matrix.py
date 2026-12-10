#!/usr/bin/env python3
"""Build the release matrix from external projects and execute every required image."""
import argparse
from hashlib import sha256
import json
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


def run(out, riscv=False):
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
            for name in ("test-result.json", "build-ir.json", "platform.lock", "resources.json"):
                shutil.copyfile(current / name, result / name)
            matrix[target] = {"board": ir["board"], "revision": ir["revision"], "image": ir["image"],
                              "execution": level, "artifact_sha256": files}
    inventory = {"format": "xplat-v03-qualification-v1", "physical_runs": 0,
                 "shared_communication_sources": common, "targets": matrix}
    with tempfile.NamedTemporaryFile(dir=out, prefix=".inventory-", delete=False) as tmp:
        temp_result = Path(tmp.name)
        tmp.write((json.dumps(inventory, indent=2, sort_keys=True) + "\n").encode())
    temp_result.replace(out / "inventory.json")
    return inventory


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--with-ch32", action="store_true", help="also exercise the documented RV32 CPU/memory model")
    args = parser.parse_args()
    try:
        validated = run(args.out, args.with_ch32)
        print("Qualified software configurations:", ", ".join(validated["targets"]))
    except (ValueError, OSError, subprocess.SubprocessError) as error:
        sys.exit(f"Matrix failed: {error}")
