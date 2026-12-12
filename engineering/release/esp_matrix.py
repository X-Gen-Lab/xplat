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
import tempfile
import time
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[2]
if not __package__:
    sys.path[:0] = [str(ROOT), str(ROOT / "host/src")]

from engineering.quality.verify_idf_payload import audit
from xplat_engine.backends.native.firmware import flash_header, ram_usage
from xplat_engine.build.frozen import engine_fingerprint
from xplat_engine.resolver import resolve
from xplat_engine.model.flash import capacity, validate_layout, validate_image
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


def sdk_layout(image, chip, python):
    """Recreate the IDF-size inputs in a private directory without trusting build paths."""
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        for name in ("link.map", "app.elf"):
            (work / name).symlink_to((image / name).resolve(strict=True))
        description = dict(target=chip, app_elf="app.elf", build_dir=str(work), build_component_info={})
        (work / "project_description.json").write_bytes(encoded(description))
        data = subprocess.check_output([python, "-I", "-m", "esp_idf_size", "--ng", "--format", "json2",
                                        work / "link.map"])
    return document(data)


def check_flash_settings(config, flash, python, application):
    settings = flash["flash_settings"]
    mode = "dout" if config.get("BOOTLOADER_FLASH_DC_AWARE") == "y" else json.loads(config["ESPTOOLPY_FLASHMODE"])
    require(mode == settings["flash_mode"] and json.loads(config["ESPTOOLPY_FLASHFREQ"]) == settings["flash_freq"]
            and json.loads(config["ESPTOOLPY_FLASHSIZE"]) == settings["flash_size"],
            "SPI settings disagree with sdkconfig")
    if application == "robot.esp":
        require(config.get("BOOTLOADER_APP_ROLLBACK_ENABLE") == "y", "gateway requires rollback")
    return flash_header(python, None, flash["chip"], settings)


def audit_idf(image, ir, lock, usage, files):
    """Reconcile the deployed image with its actual SDK configuration and linker outputs."""
    target = ir["target"]
    required = {"sdkconfig", "flash-plan.json", "bootloader.bin", "app.bin", "app.elf",
                "link.map", "partition-table.bin", "flasher_args.json"}
    require(required <= files.keys(), f"{target}: missing firmware")
    compiler = lock["compiler_headers"]
    require(sorted(ir["sources"]) == sorted(compiler["source_units"]) and
            compiler["configuration"] == files["sdkconfig"], f"{target}: units or configuration changed")
    flash = document((image / "flash-plan.json").read_bytes())
    raw = (image / "sdkconfig").read_text().splitlines()
    config = dict(line.removeprefix("CONFIG_").split("=", 1) for line in raw if line.startswith("CONFIG_"))
    board = document((ROOT / "platform/targets" / (target + ".json")).read_bytes())["config"]
    chip = board["board"]
    require(chip == ir["abi"]["soc_id"] == flash["chip"] == compiler["sdk_target"] ==
            ir["build"]["config"]["board"] == json.loads(config["IDF_TARGET"]) and
            compiler["sdk_version"] == "v5.5.6" and board["sdk_commit"] == lock["tools"]["sdk"]["commit"],
            f"{target}: wrong target, SDK or SoC")
    for field in ("architecture", "core", "soc", "part", "module", "board"):
        require(ir["abi"].get(field + "_id") == ir["hardware"].get(field, {}).get("id"),
                f"{target}: hardware ABI mismatch: {field}")
    for row in flash["images"]:
        require(row["file"] in required | {"otadata.bin"} and files.get(row["file"]) == row["sha256"] and
                (image / row["file"]).stat().st_size == row["bytes"], f"{target}: inconsistent flash images")
    settings = flash["flash_settings"]
    args = document((image / "flasher_args.json").read_bytes())
    require(args == {"flash_settings": settings, "flash_files": {hex(r["offset"]): r["file"] for r in flash["images"]}},
            f"{target}: inconsistent flashing instructions")
    effective = {"ESPTOOLPY_FLASHSIZE": json.loads(config["ESPTOOLPY_FLASHSIZE"]),
                 "PARTITION_TABLE_MD5": config.get("PARTITION_TABLE_MD5") == "y",
                 **{k: int(config[k], 0) for k in ("BOOTLOADER_OFFSET_IN_FLASH", "PARTITION_TABLE_OFFSET")}}
    rows = validate_layout(flash["images"], (image / "partition-table.bin").read_bytes(), settings, effective)
    require(rows == flash["partitions"] == usage["partitions"] and
            sum(row["bytes"] for row in flash["images"]) == usage["flash_bytes"], f"{target}: partition mismatch")
    chip_id = int(config["IDF_FIRMWARE_CHIP_ID"], 0)
    boot = (image / "bootloader.bin").read_bytes()
    python = os.environ.get("XPLAT_NATIVE_PYTHON", sys.executable)
    header = check_flash_settings(config, flash, python, ir["application"])
    validate_image(boot, chip_id, spi_header=header)
    validate_image((image / "app.bin").read_bytes(), chip_id, spi_header=header, app_elf_sha256=files["app.elf"])
    layout = sdk_layout(image, chip, python)
    require(layout["total_size"] == usage["size_tool_image_bytes"] and
            {row["name"]: row for row in layout["layout"]} == usage["banks"] and
            usage["application_bytes"] == (image / "app.bin").stat().st_size and
            usage["flash_capacity_bytes"] == capacity(settings["flash_size"]) and
            usage["partition_reserved_bytes"] == sum(row["bytes"] for row in rows) and
            usage["main_task_stack_bytes"] == int(config["ESP_MAIN_TASK_STACK_SIZE"]) and
            usage["psram_bytes"] == ir["hardware"]["storage"].get("psram_bytes") and
            usage["psram_enabled"] == (config.get("SPIRAM") == "y"), f"{target}: inaccurate resource report")
    computed = ram_usage(usage["banks"], usage["sections"])
    require("static_ram_bytes" in computed and all(usage[k] == v for k, v in computed.items()),
            f"{target}: inconsistent IDF memory report")
    return chip_id, audit(usage, (image / "app.elf").read_bytes(), (image / "app.bin").read_bytes())


def measure(image, project, target, level):
    bundle = inspect_bundle(image)
    lock, ir, usage = (bundle[key] for key in ("lock", "ir", "resources"))
    files = {**bundle["manifest"]["files"], "manifest.json": digest(image / "manifest.json")}
    require(ir["target"] == target and ir["project_file"] == "project/" + project.name and
            ir["application"] == document(project.read_bytes())["application"], f"{target}: wrong project")
    verify_input_digests(lock["inputs"], {"platform": ROOT, "project": project.parent})
    plan, _ = resolve(project, ROOT, target=target)
    require(ir == plan and lock["engine"] == engine_fingerprint(), f"{target}: incomplete inputs or changed engine")
    report = bundle.get("test")
    require((not report if level == "build" else report and report["level"] == level),
            f"{target}: incorrect execution tier")
    chip_id, payload = (None, None) if level == "host" else audit_idf(image, ir, lock, usage, files)
    return dict(target=target, board=ir.get("board"), revision=ir.get("revision"),
                hardware={k: ir["hardware"].get(k, {}).get("id") for k in
                          ("architecture", "core", "soc", "part", "module", "board")},
                configuration=files.get("sdkconfig", files["build-ir.json"]), chip_id=chip_id, payload=payload,
                sdk=lock["tools"].get("sdk", {}).get("commit"), compiler=lock["tools"]["gcc" if level == "host" else "cc"],
                sdk_version=lock["compiler_headers"].get("sdk_version"), application=ir["application"],
                toolchain=lock["tools"].get("sdk_toolchain"), level=level, files=files,
                usage={key: value for key, value in usage.items() if key != "sections"})


def record(directory, project, target, level):
    image = (directory / "current").resolve(strict=True)
    require(image.parent == directory / "generations", f"{target}: generation outside independent build")
    row = measure(image, project, target, level)
    require(digest(directory / "platform.lock") == row["files"]["platform.lock"], f"{target}: mismatched lock")
    if level != "build":
        tested, _, _ = tested_image(directory)
        require(tested.resolve() == image, f"{target}: stale execution")
    return row


def checkout_id():
    return sha256(os.fsencode(ROOT)).hexdigest()


def execution(directory, target, level):
    """Keep operation identity separate from byte-reproducible measurements."""
    log = directory.parent / (target + ".log")
    data = log.read_bytes()
    action = "build" if level == "build" else "test"
    require(f"{action} {target} OK:".encode() in data, f"{target}: incomplete execution log")
    if level != "host":
        require(b"xplat_native.elf" in data and b"Building" in data and b"bootloader" in data,
                f"{target}: no compile and link in cold log")
    attempt = None if level == "build" else tested_image(directory)[2]
    return dict(action=action, log_sha256=sha256(data).hexdigest(),
                manifest=digest(directory / "current/manifest.json"), attempt=attempt)


def run(out, name, cli, resume):
    revision = {"commit": git("rev-parse", "HEAD"), "tree": git("rev-parse", "HEAD^{tree}"), "project": name}
    require(not git("status", "--porcelain"), "use a clean worktree")
    source = ROOT / PROJECTS[name]
    external = out / "consumer"
    status = out / "matrix.json"
    stamps = out / "builds.json"
    if resume:
        ledger = document(stamps.read_bytes())
        require(ledger["checkout"] == checkout_id() and ledger["source"] == revision, "wrong build provenance")
        previous = document(status.read_bytes())
        require(previous["source"] == revision, "refusing to mix revisions")
    else:
        out.mkdir(parents=True, exist_ok=False)
        shutil.copytree(source, external, ignore=shutil.ignore_patterns("build", "__pycache__"))
        previous = {}
        ledger = dict(source=revision, checkout=checkout_id(), builds={})
    env = dict(os.environ, IDF_COMPONENT_MANAGER="0", PIP_NO_INDEX="1", PYTHONDONTWRITEBYTECODE="1")
    matrix = dict(source=revision, images={}, failures={})
    for target, level, manifest in targets(name):
        directory = out / target
        project = external / manifest
        print(f"{target} {level}", flush=True)
        try:
            if target not in previous.get("images", {}):
                started = time.monotonic_ns()
                command = cli + ["build" if level == "build" else "test", "--project", str(project),
                                 "--out-dir", str(directory), "--target", target]
                with (out / (target + ".log")).open("wb") as log:
                    subprocess.run(command, cwd=external, env=env, check=True, stdout=log, stderr=subprocess.STDOUT)
            row = record(directory, project, target, level)
            prior = previous.get("images", {}).get(target)
            require(not prior or prior == row, f"{target}: artifact identity changed on resume")
            verify_input_digests(inspect_bundle(directory / "current")["lock"]["inputs"],
                                 {"platform": ROOT, "project": source})
            evidence = execution(directory, target, level)
            if prior:
                saved = ledger["builds"][target]
                require(all(saved[k] == v for k, v in evidence.items()), f"{target}: execution changed on resume")
            else:
                ledger["builds"][target] = dict(evidence, operation=uuid4().hex,
                                                  elapsed_ns=time.monotonic_ns() - started)
            matrix["images"][target] = row
            print(f"{target} PASS {row['files']['app.elf']}", flush=True)
        except (OSError, ValueError, subprocess.CalledProcessError) as error:
            matrix["failures"][target] = str(error)
            print(f"{target} FAIL {error}", file=sys.stderr, flush=True)
        for path, value in ((stamps, ledger), (status, matrix)):
            temp = path.with_suffix(".tmp")
            temp.write_bytes(encoded(value))
            temp.replace(path)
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
