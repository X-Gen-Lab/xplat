#!/usr/bin/env python3
"""Build and execute one unchanged external Link product on all three execution domains."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[2]
TARGETS = {"host": ("host", "nm"), "avr": ("tiny", "avr-nm"),
           "g474-freertos": ("standard", os.environ.get("CROSS", "arm-none-eabi-") + "nm")}


def check():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, help="write the JSON observations to this file")
    args = parser.parse_args()
    records = {}
    shared = ["project/app/main.c", "platform/platform/components/link.session/src/session.c", "platform/platform/components/adapters/link-v1/src/xplat_link.c"]
    with tempfile.TemporaryDirectory() as tmp:
        product = Path(tmp) / "consumer"
        subprocess.run([sys.executable, ROOT / "xplat.py", "init", product, "--template", "link"], check=True)
        for target, (profile, nm) in TARGETS.items():
            out = Path(tmp) / target
            options = ["--project", product / "project.json", "--target", target, "--profile", profile, "--out-dir", out]
            for action in ("configure", "build", "test"):
                lock = [] if action == "configure" else ["--locked"]
                subprocess.run([sys.executable, ROOT / "xplat.py", action, *options, *lock], cwd=product, check=True)
            image = out / "current"
            ir = json.loads((image / "build-ir.json").read_bytes())
            symbols = {line.split()[-1] for line in subprocess.check_output(
                [nm, "--defined-only", image / "app.elf"], text=True).splitlines() if line.strip()}
            required = {"xplat_link_feed", "rt_step", "rt_link_dispatch", "rt_read", "rt_write", "rt_now_ms"}
            if not required <= symbols or ("vTaskStartScheduler" in symbols) != (target == "g474-freertos"):
                raise ValueError(f"{target}: linked symbols do not match the configured execution domain")
            result = json.loads((image / "test-result.json").read_bytes())
            resources = json.loads((image / "resources.json").read_bytes())
            records[target] = {"profile": profile, "providers": ir["providers"],
                               "application_sources": {key: ir["inputs"][key] for key in shared},
                               "elf_sha256": hashlib.sha256((image / "app.elf").read_bytes()).hexdigest(),
                               "resources": {key: resources[key] for key in ("flash_bytes", "static_ram_bytes", "load_bytes") if key in resources},
                               "test": result}
    reference = records["host"]["application_sources"]
    if any(record["application_sources"] != reference for record in records.values()):
        raise ValueError("targets used different portable application sources")
    document = json.dumps(records, indent=2, sort_keys=True) + "\n"
    if args.out:
        args.out.write_text(document)
    else:
        print(document, end="")


if __name__ == "__main__":
    check()
