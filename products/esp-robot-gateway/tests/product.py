"""Qualify a fresh six-member consumer from an exact local Git revision."""
import argparse
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time
import zipfile

from model_support import check


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def export(repository, revision, work):
    check(re.fullmatch("[a-f0-9]{40}", revision), "pass a full frozen Git SHA")
    tree = subprocess.check_output(["git", "-C", repository, "rev-parse", revision + "^{tree}"], text=True).strip()
    work.mkdir(parents=True, exist_ok=False)
    source = work / "platform"
    source.mkdir()
    with subprocess.Popen(["git", "-C", repository, "archive", revision], stdout=subprocess.PIPE) as archive:
        subprocess.run(["tar", "-xf", "-", "-C", source], stdin=archive.stdout, check=True)
        check(archive.wait() == 0, "failed candidate export")
    shutil.copytree(source / "products/esp-robot-gateway", work / "consumer")
    return {"source": revision, "tree": tree, "scope": "fresh export and external consumer", "checks": {}}


def qualify(work, report, positive_only):
    source, output, project, logs = (work / name for name in ("platform", "out", "consumer", "logs"))
    logs.mkdir()
    descriptor = project / "product.json"

    def save():
        (work / "evidence.json").write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")

    def cli(label, op, *arguments, failure=None):
        command = [sys.executable, source / "xplat.py", op, "--product", descriptor, "--out-dir", output, *arguments]
        log = logs / (label + ".log")
        before = time.monotonic()
        print(datetime.now(timezone.utc).isoformat(), "starting", label, flush=True)
        with log.open("wb") as records:
            proc = subprocess.run(command, cwd=work, stdout=records, stderr=subprocess.STDOUT, timeout=10800)
        text = log.read_text(errors="replace")
        event = {"operation": op, "exit": proc.returncode, "seconds": round(time.monotonic() - before, 2),
                 "log_sha256": digest(log), "arguments": [str(v).replace(str(work), "$RUN") for v in arguments]}
        if failure is not None:
            errors = [line for line in text.splitlines() if "ERROR:" in line and failure in line]
            event["error"] = (errors or [""])[-1].replace(str(work), "$RUN")
        report["checks"][label] = event
        save()
        if failure is None:
            check(proc.returncode == 0, text[-1600:])
        else:
            check(proc.returncode != 0 and failure in event["error"], text[-1600:])
        return text

    cli("01-configure", "configure")
    cli("02-test", "test", "--locked")
    cli("03-package", "package", "--locked")
    archive = output / "esp-robot-gateway-0.6.0.zip"
    expected, saved = digest(archive), archive.resolve()
    verified = work / "verified"
    verified.mkdir()
    for item in (archive, output / "product.lock", output / "product-build.json", descriptor):
        shutil.copyfile(item, verified / item.name)
    check(digest(verified / archive.name) == expected, "archive copy mismatch")
    report.update(sha256=expected, lock=digest(output / "product.lock"), package_bytes=archive.stat().st_size)
    cli("04-local", "verify", "--archive", archive)
    cli("05-detached", "verify", "--archive", verified / archive.name, "--sha256", expected)
    with zipfile.ZipFile(verified / archive.name) as bundle:
        inventory = json.loads(bundle.read("inventory.json"))
        check(len(inventory["images"]) == len(inventory["verification"]) == 6, "missing member")
        report["images"] = {
            key: {"firmware_ids": {k: v for k, v in files.items() if k.startswith("app.")},
                  "receipt": inventory["verification"][key]["report"]}
            for key, files in inventory["images"].items()
        }
    save()
    if positive_only:
        return
    cli("06-false-digest", "verify", "--archive", archive, "--sha256", "0" * 64, failure="digest")
    original = descriptor.read_bytes()
    try:
        descriptor.write_bytes(original + b"\n")
        cli("07-stale-lock", "test", "--locked", failure="product lock mismatch")
    finally:
        descriptor.write_bytes(original)
    cli("08-revoked", "package", "--locked", failure="successful current test")
    linux = project / "linux/main.c"
    healthy = linux.read_text()
    trigger = "if (argc == 1)\n        return 0;"
    check(healthy.count(trigger) == 1, "Linux entry changed")
    try:
        linux.write_text(healthy.replace(trigger, "if (argc == 1)\n        return 23;"))
        report["negative_source"] = digest(linux)
        cli("09-new-candidate", "configure")
        report["negative_lock"] = digest(output / "product.lock")
        check(report["lock"] != report["negative_lock"], "failed member did not alter product lock")
        text = cli("10-member-failed", "test", "--locked", failure="23")
        passed = [line.split(" OK:")[0] for line in text.splitlines() if line.startswith("test ") and " OK:" in line]
        check(len(passed) == 5, f"unexpected member order {passed}")
        report["passed_before_failure"] = passed
        cli("11-blocked", "package", "--locked", failure="successful current test")
    finally:
        linux.write_text(healthy)
    check(archive.resolve() == saved and digest(archive) == expected, "healthy archive changed")
    cli("12-last-good", "verify", "--archive", archive)
    cli("13-independent", "verify", "--archive", archive, "--sha256", expected)
    report.update(published_intact=True, restored_source=digest(linux))
    check(digest(linux) == digest(source / "products/esp-robot-gateway/linux/main.c"), "consumer source drift")
    save()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--revision", required=True, help="full candidate Git SHA")
    parser.add_argument("--repository", type=Path, default=Path(__file__).resolve().parents[3])
    parser.add_argument("--work", required=True, type=Path, help="new output directory")
    parser.add_argument("--positive-only", action="store_true", help="skip intentional failures")
    args = parser.parse_args()
    work = args.work.resolve()
    report = export(args.repository.resolve(strict=True), args.revision, work)
    qualify(work, report, args.positive_only)
    print("Product PASS", report["sha256"])


if __name__ == "__main__":
    main()
