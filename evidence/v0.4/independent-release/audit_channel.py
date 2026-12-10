#!/usr/bin/env python3
"""Independent read-only audit of the v0.4 GitHub delivery channel.

Use an authenticated gh for Actions and unpublished draft metadata. Download the
candidate into its own directory first. No workflow, ref or release is modified.
"""
import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
from zipfile import ZipFile


REPO = "X-Gen-Lab/xplat"
GATES = {"ci.yml", "docs.yml", "upstream-components.yml", "reproducibility.yml"}
TARGETS = {"host", "avr", "g474-bare", "g474-freertos", "at89s52", "ch32v203", "esp32s3-idf", "zephyr-native"}
ARCHIVE_NAMES = {"xplat-software-release", "xplat-independent-rebuild"}
HEX = re.compile(r"[a-f0-9]{64}")


def insist(ok, message):
    if not ok:
        raise ValueError(message)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def api(path):
    return json.loads(subprocess.check_output(["gh", "api", f"repos/{REPO}/{path}"]))


def pull_receipt(body):
    receipts = []
    for block in re.findall(r"^\s*```json\s*\n(.*?)\n\s*```", body, flags=re.M | re.S | re.I):
        value = json.loads(block)
        if isinstance(value, dict) and value.get("format") == "xplat-independent-rebuild-v1":
            receipts.append(value)
    insist(len(receipts) == 1, "release body must retain exactly one complete builders.json")
    return receipts[0]


def check_bytes(directory, revision, receipt):
    members = list(directory.iterdir())
    insist(all(f.is_file() and not f.is_symlink() for f in members), "asset directory must contain regular files")
    digests = {f.name: sha(f.read_bytes()) for f in members}
    q = json.loads((directory / "qualification.json").read_bytes())
    version = q["version"]
    wheel = f"xplat_engine-{version}"
    proof = f"xplat-v{version}-verification.zip"
    names = {"SHA256SUMS", "qualification.json", "release-notes.md", "support-matrix.json", proof,
             f"xplat-v{version}.spdx.json", f"xplat-sdk-{version}.tar.gz", f"{wheel}.tar.gz",
             f"{wheel}-py3-none-any.whl", "robot-lab-0.3.0.zip"}
    insist(set(digests) == names and version == "0.4.0", "asset set or release version differs")
    lines = (directory / "SHA256SUMS").read_text("ascii").splitlines()
    expected = sorted(f"{value}  {name}" for name, value in digests.items() if name != "SHA256SUMS")
    insist(sorted(lines) == expected, "SHA256SUMS does not cover the actual delivery exactly")
    insist(receipt["format"] == "xplat-independent-rebuild-v1" and receipt["repository"] == REPO and
           receipt["source_revision"] == revision and re.fullmatch(r"[1-9][0-9]*", str(receipt["workflow_run_id"])),
           "builder receipt identifies a different repository, revision or run")
    builders = receipt["builders"]
    insist(set(builders) == {"first", "second"} and builders["first"] == builders["second"] and
           HEX.fullmatch(builders["first"]["inventory_sha256"]) and
           builders["first"]["sha256sums_sha256"] == digests["SHA256SUMS"], "builder inventories differ")
    matrix = json.loads((directory / "support-matrix.json").read_bytes())
    insist(matrix["source_revision"] == q["source_revision"] == revision and
           matrix["version"] == version and q["scope"] == "software" and matrix["physical_runs"] == 0 and
           all(doc[key] == "BLOCKED" for doc in (q, matrix) for key in ("physical_hil", "production")),
           "qualification scope or revision differs")
    rows = matrix["targets"]
    insist(len(rows) == len(TARGETS) and {r["target"] for r in rows} == TARGETS, "missing target observations")
    insist(set(q["records"]["targets"]) == {r["receipt"] for r in rows}, "target qualification records differ")
    with ZipFile(directory / proof) as archive:
        for row in rows:
            level = "host" if row["target"] == "host" else "model"
            raw = archive.read(row["receipt"])
            result = json.loads(raw)
            insist(sha(raw) == row["receipt_sha256"] and row["evidence_level"] == result["level"] == level and
                   result.get("exit_code", 0) == 0, f"execution report mismatch for {row['target']}")
    return digests


def check_ci(revision, receipt):
    run_id = str(receipt["workflow_run_id"])
    run = api(f"actions/runs/{run_id}")
    insist(run["repository"]["full_name"] == REPO and run["head_repository"]["full_name"] == REPO
           and run["head_sha"] == revision and run["path"] == ".github/workflows/reproducibility.yml" and
           (run["event"], run["head_branch"], run["status"], run["conclusion"]) ==
           ("push", "main", "completed", "success"), "untrusted builder run")
    gates = {}
    for filename in sorted(GATES):
        runs = api(f"actions/workflows/{filename}/runs?branch=main&event=push&head_sha={revision}&per_page=100")
        current = [item for item in runs["workflow_runs"] if item["head_sha"] == revision and
                   item["head_branch"] == "main" and item["event"] == "push" and
                   item["repository"]["full_name"] == item["head_repository"]["full_name"] == REPO and
                   item["path"] == ".github/workflows/" + filename]
        insist(current, f"missing main push for {filename}")
        last = max(current, key=lambda item: (item["run_number"], item["run_attempt"]))
        insist((last["status"], last["conclusion"]) == ("completed", "success"), f"latest {filename} did not pass")
        gates[filename] = last["id"]
    insist(str(gates["reproducibility.yml"]) == run_id, "evidence is from a superseded rebuild")
    jobs = api(f"actions/runs/{run_id}/jobs?per_page=100&filter=latest")["jobs"]
    selected = {}
    for label in ("first / rebuild", "second / rebuild"):
        found = [j for j in jobs if j["name"] == label and j["conclusion"] == "success"]
        insist(len(found) == 1 and found[0]["runner_id"], f"missing identified builder for {label}")
        selected[label] = (found[0]["id"], found[0]["runner_id"])
    insist(len({j[1] for j in selected.values()}) == 2, "independent builder runner IDs are equal")
    artifacts = api(f"actions/runs/{run_id}/artifacts?per_page=100")["artifacts"]
    observed = {a["name"]: a["digest"] for a in artifacts if a["name"] in ARCHIVE_NAMES and
                a["workflow_run"]["head_sha"] == revision and str(a["workflow_run"]["id"]) == run_id}
    insist(observed.keys() == ARCHIVE_NAMES and
           all(re.fullmatch(r"sha256:[0-9a-f]{64}", d) for d in observed.values()), "missing Actions artifact digests")
    return {"main_push_checks": gates, "builder_jobs_and_runner_ids": selected, "actions_archive_digests": observed}


def check_release(release_id, revision, receipt, digests):
    record = api(f"releases/{release_id}")
    insist(record["target_commitish"] == revision and record["tag_name"] == "v0.4.0", "release identity differs")
    ref = api("git/ref/tags/v0.4.0")
    insist(ref["object"]["type"] == "tag", "release ref must be an annotated tag")
    tag = api("git/tags/" + ref["object"]["sha"])
    insist((tag["tag"], tag["object"]["type"], tag["object"]["sha"]) == ("v0.4.0", "commit", revision),
           "tag does not name the qualified source")
    remote = {a["name"]: a["digest"] for a in record["assets"] if a["state"] == "uploaded"}
    insist(remote == {name: "sha256:" + digest for name, digest in digests.items()}, "GitHub asset digests differ")
    insist(pull_receipt(record["body"]) == receipt, "durable builder receipt differs from Actions")
    return {"draft": record["draft"], "tag": tag["tag"], "release_id": release_id}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--revision", required=True)
    p.add_argument("--assets", required=True, type=Path)
    p.add_argument("--builders", required=True, type=Path)
    p.add_argument("--live-ci", action="store_true", help="query GitHub while Actions run records are retained")
    p.add_argument("--release-id", type=int, help="verify draft or published asset digests and preserved receipt")
    args = p.parse_args()
    insist(re.fullmatch("[a-f0-9]{40}", args.revision), "full source commit required")
    receipt = json.loads(args.builders.read_bytes())
    digests = check_bytes(args.assets, args.revision, receipt)
    report = {"revision": args.revision, "assets": digests, "workflow_run_id": receipt["workflow_run_id"]}
    if args.live_ci:
        report.update(check_ci(args.revision, receipt))
    if args.release_id:
        report.update(check_release(args.release_id, args.revision, receipt, digests))
    print(json.dumps(report, sort_keys=True, indent=2))


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, KeyError, subprocess.SubprocessError) as error:
        sys.exit(f"Release channel rejected: {error}")
