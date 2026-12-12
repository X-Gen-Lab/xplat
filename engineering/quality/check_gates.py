#!/usr/bin/env python3
"""Check signed physical qualification and the dependencies of accepted XP tasks."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

if not __package__:
    checkout = Path(__file__).resolve().parents[2]
    sys.path[:0] = [str(checkout), str(checkout / "host/src")]

from engineering.governance.github_plan import completed, ROOT, unique_keys, validate
from engineering.release.verify_release import verify


TARGETS = {"avr", "g474-bare", "g474-freertos", "esp32s3"}
# For XP-008 one measured board plus the signed three-board inventory is sufficient.
REQUIRED_TARGETS = {
    "XP-008": set(),
    "XP-013": {"avr", "g474-freertos"},
    "XP-017": {"g474-bare", "g474-freertos", "esp32s3"},
    "XP-020": {"g474-freertos"},
    "XP-021": {"esp32s3"},
    "XP-022": {"avr", "g474-freertos", "esp32s3"},
    "XP-023": {"avr", "g474-freertos", "esp32s3"},
    "XP-024": {"avr", "g474-freertos", "esp32s3"},
    "XP-025": {"avr", "g474-freertos", "esp32s3"},
    "XP-027": TARGETS,
}
BASELINE = {f"XP-{i:03d}" for i in range(1, 29)}


def require(condition, why):
    if not condition:
        raise ValueError(why)


def fields(obj, keys):
    require(isinstance(obj, dict) and set(obj) == set(keys.split()), "expected fields: " + keys)


def text_field(obj, key):
    value = obj.get(key)
    require(isinstance(value, str) and value.strip() and value == value.strip()
            and value.casefold() not in {"unknown", "n/a", "tbd", "pending", "none", "待定"},
            "missing or placeholder " + key)


def digest(path):
    with path.open("rb") as stream:
        result = hashlib.sha256()
        for part in iter(lambda: stream.read(65536), b""):
            result.update(part)
        return result.hexdigest()


def evidence(ref, root):
    fields(ref, "file sha256")
    text_field(ref, "file")
    name = Path(ref["file"])
    require(not name.is_absolute() and ".." not in name.parts, "expected relative evidence file")
    path = (root / name).resolve()
    require(path.is_relative_to(root) and path.is_file() and path.stat().st_size > 0,
            "missing evidence file or path outside controlled root")
    require(isinstance(ref["sha256"], str) and re.fullmatch("[0-9a-f]{64}", ref["sha256"])
            and digest(path) == ref["sha256"], "evidence digest mismatch")


def physical_runs(record, root):
    runs = record["runs"]
    require(isinstance(runs, list), "physical runs must be a list")
    require(not runs or record["facts"]["bench"] == "available", "physical run requires available bench")
    results = {}
    for run in runs:
        require(isinstance(run, dict), "invalid physical run")
        final = run.get("task") == "XP-027"
        fields(run, "task target kind serial revision fixture instrument authorization firmware report"
               + (" candidate_sha256" if final else ""))
        require(run["kind"] == "physical", "physical proof required; model results cannot qualify")
        task, target = run["task"], run["target"]
        require(isinstance(task, str) and task in REQUIRED_TARGETS, "unknown physical qualification task")
        require(isinstance(target, str) and target in TARGETS, "unknown physical target")
        for key in ("serial", "revision", "fixture", "instrument", "authorization"):
            text_field(run, key)
        for key in ("firmware", "report"):
            evidence(run[key], root)
        require(run["firmware"]["sha256"] != run["report"]["sha256"], "report must identify a separate capture")
        if final:
            require(isinstance(run["candidate_sha256"], str) and re.fullmatch("[0-9a-f]{64}", run["candidate_sha256"]),
                    "invalid tested release artifact digest")
        per_target = results.setdefault(task, {})
        require(target not in per_target, "duplicate physical qualification: " + task + " " + target)
        per_target[target] = run
    return results


def check(args):
    backlog_data = args.backlog.read_bytes()
    _, tasks, order = validate(json.loads(backlog_data, object_pairs_hook=unique_keys))
    require(BASELINE <= tasks.keys(), "missing baseline XP task")
    done = {key for key in order if completed(tasks[key])}
    for key in order:
        if key in done:
            for parent in tasks[key]["depends_on"]:
                require(parent in done, f"{key} requires {parent} done")

    data = args.record.read_bytes()
    record = json.loads(data, object_pairs_hook=unique_keys)
    fields(record, "schema facts backlog_sha256 legacy_decision bench_scope runs release")
    require(type(record["schema"]) is int and record["schema"] == 1, "unsupported qualification schema")
    facts = record["facts"]
    fields(facts, "legacy bench")
    require(facts["legacy"] in ("not_designed", "identified") and facts["bench"] in ("unavailable", "available"),
            "invalid declaration of legacy assets or bench availability")
    root = args.evidence_root.resolve()
    require(root.is_dir(), "missing evidence root")
    legacy = record["legacy_decision"]
    if legacy is not None:
        fields(legacy, "kind scope authority decision")
        require(legacy["kind"] in ("new_design", "historical"), "unrecognized legacy decision")
        require(legacy["kind"] != "historical" or facts["legacy"] == "identified",
                "historical compatibility requires identified assets")
        for key in ("scope", "authority"):
            text_field(legacy, key)
        evidence(legacy["decision"], root)
    require("XP-007" not in done or legacy is not None, "XP-007 missing approved scope decision")
    if record["bench_scope"] is not None:
        evidence(record["bench_scope"], root)
    require("XP-008" not in done or record["bench_scope"] is not None, "XP-008 missing inventory and constraints")
    runs = physical_runs(record, root)
    for task in sorted(done & REQUIRED_TARGETS.keys()):
        observed = runs.get(task, {})
        require(observed and REQUIRED_TARGETS[task] <= observed.keys(), task + " missing physical target coverage")
    if "XP-017" in done:
        bare, rtos = (runs["XP-017"][name] for name in ("g474-bare", "g474-freertos"))
        require((bare["serial"], bare["revision"]) == (rtos["serial"], rtos["revision"]),
                "XP-017 requires both modes on the same board")
    release = record["release"]
    if release is not None:
        fields(release, "authority approval artifact")
        text_field(release, "authority")
        for key in ("artifact", "approval"):
            evidence(release[key], root)
        if "XP-027" in done:
            require(all(run["candidate_sha256"] == release["artifact"]["sha256"]
                        for run in runs["XP-027"].values()), "tested candidate differs from release artifact")

    require("XP-028" not in done or BASELINE <= done, "XP-028 requires all baseline XP tasks done")
    require("XP-028" not in done or release is not None, "XP-028 missing release approval")
    signed_claim = done & (REQUIRED_TARGETS.keys() | {"XP-028"})
    if "XP-007" in done and legacy["kind"] == "historical":
        signed_claim.add("XP-007")
    if record["backlog_sha256"] is not None:
        require(record["backlog_sha256"] == hashlib.sha256(backlog_data).hexdigest(), "signed backlog digest mismatch")
    if signed_claim or args.signature:
        require(args.signature and args.trusted_key and args.key_sha256, "qualification signature and independent trust required")
        require(record["backlog_sha256"] is not None, "qualification signature must bind backlog digest")
        # Check the signature over exactly the bytes used above.
        with tempfile.TemporaryDirectory() as tmp:
            signed = Path(tmp) / "qualification.json"
            signed.write_bytes(data)
            verify(signed, args.signature, args.trusted_key, args.key_sha256)

    print(f"product plan: consistent ({len(done)} tasks recorded complete); software promotion uses engineering/governance/governance.py")
    print(f"declared inputs: legacy={facts['legacy']}; bench={facts['bench']}")
    if "XP-028" not in done:
        print("production: BLOCKED (unfinished: " + ", ".join(sorted(BASELINE - done)) + ")")
        return 1 if args.production else 0
    if args.production:
        require(args.artifact and args.artifact.is_file() and digest(args.artifact) == release["artifact"]["sha256"],
                "actual release artifact missing or mismatched")
        print("production: PASS (candidate bytes match signed qualification)")
    else:
        print("production: signed record present; use --production --artifact to verify delivery bytes")
    return 0


def main():
    env = os.environ.get
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--backlog", type=Path, default=ROOT / "engineering/governance/backlog.json")
    parser.add_argument("--record", type=Path, default=env("XPLAT_GATE_RECORD", ROOT / "engineering/governance/qualification.json"))
    parser.add_argument("--evidence-root", type=Path, default=env("XPLAT_GATE_EVIDENCE_ROOT", ROOT))
    parser.add_argument("--production", action="store_true")
    parser.add_argument("--artifact", type=Path)
    parser.add_argument("--trusted-key", type=Path, default=env("XPLAT_GATE_TRUSTED_KEY"))
    parser.add_argument("--key-sha256", default=env("XPLAT_GATE_KEY_SHA256"))
    parser.add_argument("--signature", type=Path, default=env("XPLAT_GATE_SIGNATURE"))
    try:
        return check(parser.parse_args())
    except (ValueError, OSError, subprocess.SubprocessError) as error:
        print("Rejected:", error, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
