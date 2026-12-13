#!/usr/bin/env python3
"""Build the release matrix from external projects and execute every required image."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[2]
if not __package__:
    checkout = Path(__file__).resolve().parents[2]
    sys.path[:0] = [str(checkout), str(checkout / "host/src")]

from xplat_engine.model.build import IMAGE_FORMAT
from xplat_engine.verification.images import inspect_bundle
from xplat_engine.verification.receipts import validate_report
from xplat_engine.model.manifest import unique_keys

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


def source_blob(revision, name):
    return subprocess.check_output(["git", "show", revision + ":" + name], cwd=ROOT)


def document(raw):
    return json.loads(raw, object_pairs_hook=unique_keys)


def validate_tested_inventory(target, files, firmware):
    required = {*RECORDS, firmware, "link.map", "composition.json", "manifest.json"}
    require(required <= files.keys() and all(
        Path(name).name == name and isinstance(value, str) and re.fullmatch(r"[0-9a-f]{64}", value)
        for name, value in files.items()), f"{target}: incomplete tested image inventory")
    manifest = {"format": IMAGE_FORMAT, "files": {k: v for k, v in files.items() if k != "manifest.json"}}
    require(sha256(encoded(manifest)).hexdigest() == files["manifest.json"],
            f"{target}: tested image manifest mismatch")


def image_inventory(current):
    manifest = inspect_bundle(current)["manifest"]
    return {**manifest["files"], "manifest.json": digest(current / "manifest.json")}


def validate_native_inventory(target, files, *, legacy=False):
    """Bind the complete native output set to the manifest, including the ESP bootloader."""
    required = {*RECORDS, "app.elf", "link.map", "composition.json", "manifest.json"}
    if target == "esp32s3-idf":
        required.update(("app.bin", "partition-table.bin", "bootloader.bin", "flasher_args.json"))
        if not legacy:
            required.update(("flash-plan.json", "sdkconfig", "bootloader.elf", "bootloader.map"))
    require(files.keys() == required, f"{target}: incomplete native image inventory")
    validate_tested_inventory(target, files, NATIVE[target][1])


def validate_native_records(target, row, records, revision, source, *, legacy=False):
    """Check target, model observations, and portable image hashes against the reviewed source."""
    require(target in NATIVE and row.get("source_revision") == revision and row.get("execution") == "model",
            f"{target}: incorrect native target, source revision or execution level")
    files = row["artifact_sha256"]
    validate_native_inventory(target, files, legacy=legacy)
    require(set(records) == set(RECORDS) and all(sha256(raw).hexdigest() == files[k] for k, raw in records.items()),
            f"{target}: native record digest mismatch")
    plan = document(records["build-ir.json"])
    lock = document(records["platform.lock"])
    registered = document(source(f"platform/targets/{target}.json"))
    require(plan["target"] == registered["id"] == target and plan["build"]["backend"] == registered["backend"] == "native"
            and all(row[k] == plan[k] == registered[k] for k in ("board", "revision", "image")),
            f"{target}: native registration differs from receipt")
    require(lock["plan_sha256"] == files["build-ir.json"] == files["composition.json"] and lock["inputs"] == plan["inputs"]
            and lock["tools"]["sdk"]["commit"] == plan["build"]["config"]["sdk_commit"] == registered["config"]["sdk_commit"],
            f"{target}: native input or SDK lock mismatch")
    require(document(records["resources.json"]).get("scope"), f"{target}: missing native resource scope")
    report = document(records["test-result.json"])
    if legacy:
        validate_report(report)
    else:
        validate_report(report, require_status=True, plan=plan, tools=lock["tools"])
    require(report["level"] == "model" and report.get("exit_code") == 0
            and plan["test"]["executor"] == registered["test"]["executor"], f"{target}: missing successful native model run")
    if target == "zephyr-native":
        require(report["model"] == "zephyr-native-sim" and report.get("observed") == plan["test"]["success_line"]
                == registered["test"]["success_line"], f"{target}: missing native_sim observation")
        return
    vector_path = registered["test"]["files"]["vectors"].removeprefix("@xplat/")
    vector_key = "platform/" + vector_path
    vectors = source(vector_path)
    require(report["model"] == "esp32s3" and vector_key == plan["test"]["files"]["vectors"]
            and report.get("vector_sha256") == plan["inputs"][vector_key] == sha256(vectors).hexdigest(),
            f"{target}: UART vector input differs from the registered suite")
    if not legacy:
        model_tools = lock["tools"].get("executor", {})
        for name in ("qemu", "rom"):
            fingerprint = model_tools.get(name, "")
            require(re.fullmatch("[0-9a-f]{64}", fingerprint) and report.get(name + "_sha256") == fingerprint,
                    f"{target}: model {name} differs from lock")
        observed = []
        for item in document(vectors)["vectors"]:
            if item["payload"] is None:
                observed.append({"case": item["id"], "echo": "", "quiet_ms": 400})
            else:
                observed.append({"case": item["id"], "echo": bytes.fromhex(item["wire"]).hex()})
        require(observed and report.get("observations") == observed, f"{target}: incomplete UART observations")


def _write_native_receipt(target, current, destination, revision):
    entries = list(current.iterdir())
    require(all(not p.is_symlink() and p.is_file() for p in entries), "native image contains a non-regular member")
    files = {p.name: digest(p) for p in entries}
    records = {name: (current / name).read_bytes() for name in RECORDS}
    plan = document(records["build-ir.json"])
    row = {"source_revision": revision, "board": plan["board"], "revision": plan["revision"],
           "image": plan["image"], "execution": "model", "artifact_sha256": files}
    validate_native_records(target, row, records, revision, lambda name: source_blob(revision, name))
    if destination.exists():
        raise ValueError(f"native receipt already exists: {destination}")
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=destination.parent, prefix=".native-receipt-") as private:
        stage = Path(private) / "receipt"
        stage.mkdir()
        for name, raw in records.items():
            (stage / name).write_bytes(raw)
        (stage / "receipt.json").write_bytes(encoded(row))
        stage.rename(destination)


def capture_native(target, current, destination, artifacts=None):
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
        if artifacts is not None:
            shutil.copytree(produced, artifacts / target)


def run(out, riscv=False, native=None, artifacts=None):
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
            current = (dest / "current").resolve(strict=True)
            built = image_inventory(current)
            ir = json.loads((current / "build-ir.json").read_bytes())
            lock = json.loads((current / "platform.lock").read_bytes())
            require(ir["target"] == target and ir["profile"] == profile and lock["plan_sha256"] == built["build-ir.json"],
                    f"{target}: incorrect target/profile or IR/lock binding")
            if example == "communication":
                app_sources = {key: ir["inputs"][key] for key in ir["sources"] if key.startswith("project/")}
                require(app_sources, f"{target}: no consumer communication source")
                if not common:
                    common = app_sources
                require(common == app_sources, f"{target}: communication sources diverged")
            action = "test" if level == "host" else "simulate"
            subprocess.run([*cli, action, *args, "--locked"], check=True, cwd=consumer)
            current = (dest / "current").resolve(strict=True)
            files = image_inventory(current)
            validate_tested_inventory(target, files, firmware)
            report = json.loads((current / "test-result.json").read_bytes())
            validate_report(report, require_status=True, plan=ir, tools=lock["tools"])
            require(report.get("level") == level, f"{target}: expected {level} execution, received {report}")
            payload = files.keys() - {"manifest.json", "test-result.json"}
            require({name: files[name] for name in payload} ==
                    {name: built[name] for name in built.keys() - {"manifest.json"}},
                    f"{target}: execution used different build outputs")
            result = out / target
            result.mkdir(exist_ok=True)
            for name in RECORDS:
                shutil.copyfile(current / name, result / name)
            if artifacts is not None:
                shutil.copytree(current, artifacts / target)
            matrix[target] = {"board": ir["board"], "revision": ir["revision"], "image": ir["image"],
                              "execution": level, "artifact_sha256": files}
    if native is not None:
        revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
        for target in NATIVE:
            source = native / target
            entries = list(source.iterdir())
            require({p.name for p in entries} == {"receipt.json", *RECORDS}
                    and all(p.is_file() and not p.is_symlink() for p in entries), "incomplete native evidence")
            row = document((source / "receipt.json").read_bytes())
            records = {name: (source / name).read_bytes() for name in RECORDS}
            validate_native_records(target, row, records, revision, lambda name: source_blob(revision, name))
            dest = out / target
            dest.mkdir()
            for name, raw in records.items():
                (dest / name).write_bytes(raw)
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
    parser.add_argument("--artifacts", type=Path, help="save full images actually executed locally to this directory")
    parser.add_argument("--with-ch32", action="store_true", help="also exercise the documented RV32 CPU/memory model")
    args = parser.parse_args()
    try:
        if args.capture_native:
            capture_native(args.capture_native, args.current, args.out, args.artifacts)
            sys.exit(0)
        validated = run(args.out, args.with_ch32, args.native_evidence, args.artifacts)
        print("Qualified software configurations:", ", ".join(validated["targets"]))
    except (KeyError, OSError, TypeError, ValueError, subprocess.SubprocessError) as error:
        sys.exit(f"Matrix failed: {error}")
