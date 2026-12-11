"""Exercise ordinary release and evidence errors on isolated Git snapshots of the v0.4 candidate."""
import argparse
import json
import os
import shutil
import signal
from pathlib import Path
import subprocess
import sys
import tempfile


def invoke(repo, args, terms=()):
    with subprocess.Popen(args, cwd=repo, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          start_new_session=True) as process:
        try:
            output, _ = process.communicate(timeout=90)
        except subprocess.TimeoutExpired as error:
            os.killpg(process.pid, signal.SIGKILL)
            process.communicate()
            raise ValueError(f"promotion command exceeded 90 seconds: {args}") from error
        if terms:
            if process.returncode == 0 or not all(word in output for word in terms):
                raise ValueError(f"expected a refusal containing {terms}, observed {process.returncode}\n{output}")
        elif process.returncode:
            raise ValueError(f"command failed: {output}")
        return output.strip()


def git(repo, *args):
    return invoke(repo, ["git", "-c", "user.name=QA negative fixture", "-c", "user.email=qa@invalid.example", *args])


def assess(source, revision, candidate_assets):
    selected = git(source, "rev-parse", "--verify", "--end-of-options", revision + "^{commit}")
    with tempfile.TemporaryDirectory(prefix="promotion-negative-") as tmp:
        root = Path(tmp)
        checkout = root / "checkout"
        git(root, "clone", "-q", "--no-local", "--no-checkout", str(source), str(checkout))
        git(checkout, "fetch", "-q", str(source), selected)
        git(checkout, "checkout", "-q", "--detach", selected)
        assets = root / "empty-assets"
        assets.mkdir()
        governance = [sys.executable, "engineering/governance/governance.py"]
        report = {}
        status = json.loads(invoke(checkout, [*governance, "status"]))
        if status["physical_hil"] != "BLOCKED" or status["production"] != "BLOCKED":
            raise ValueError("v0.4 product prerequisites changed; this test requires the recorded unsupported bench")
        report["physical_prerequisites"] = invoke(checkout, [sys.executable, "engineering/quality/check_gates.py", "--production"],
                                                  ["production: BLOCKED", "bench=unavailable"]).splitlines()[-1]
        report["unapproved_candidate"] = invoke(checkout, [*governance, "candidate"],
                                                ["Rejected:"]).splitlines()[-1]
        if candidate_assets:
            refusal = invoke(checkout, [*governance, "release", "--assets", str(candidate_assets)],
                             ["Release failed:"])
            if "evidence" not in refusal and "tasks outside" not in refusal and "software blocker" not in refusal:
                raise ValueError(f"release did not reach the unsigned governance gate: {refusal}")
            report["unapproved_release_assets"] = refusal.splitlines()[-1]
            changed = shutil.copytree(candidate_assets, root / "changed-asset")
            matrix_path = changed / "support-matrix.json"
            matrix = json.loads(matrix_path.read_bytes())
            matrix["physical_runs"] = 1
            matrix_path.write_text(json.dumps(matrix) + "\n")
            tampered = invoke(checkout, [sys.executable, "engineering/release/software_release.py", "--revision",
                                         selected, "--verify", str(changed)], ["Release failed:"])
            if tampered == refusal:
                raise ValueError("changed support matrix reached the same governance gate as intact artifacts")
            report["changed_support_matrix"] = tampered.splitlines()[-1]
        report["empty_asset_directory"] = invoke(checkout, [sys.executable, "engineering/release/software_release.py", "--revision",
                                                             selected, "--verify", str(assets)],
                                                ["incomplete or unexpected"]).splitlines()[-1]

        def altered(label, change, action, expected):
            git(checkout, "checkout", "-q", "--detach", selected)
            name = "engineering/governance/iteration.json"
            path = checkout / name
            plan = json.loads(path.read_bytes())
            change(plan)
            path.write_text(json.dumps(plan, indent=2) + "\n")
            git(checkout, "add", name)
            git(checkout, "commit", "-qm", "test fixture " + label)
            report[label] = invoke(checkout, [*governance, action], expected).splitlines()[-1]

        altered("same_actor", lambda p: p["roles"].update(independent_qa=p["roles"]["host_engineer"]),
                "validate", ["independent actors"])
        altered("unmeasured_hil", lambda p: p["qualification_scope"].update(physical_hil="PASS"),
                "validate", ["invalid qualification scope"])
        altered("missing_authority", lambda p: p["authorities"].update(master="docs/missing-master.md"),
                "validate", ["docs/missing-master.md"])
        altered("open_blocker", lambda p: p["defects"].append(
            {"id": "QA-FIXTURE", "severity": "P1", "state": "OPEN", "task": "XP-049",
             "problem": "Fixture blocks promotion", "evidence": "engineering/records/v0.4/baseline.md"}),
                "candidate", ["open software blockers", "QA-FIXTURE"])
        return {"revision": selected, "refusals": report}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, default=Path.cwd())
    parser.add_argument("--revision", default="HEAD", help="the pre-signature candidate commit")
    parser.add_argument("--assets", type=Path, help="complete, independently rebuilt unsigned candidate assets")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    data = json.dumps(assess(args.repo.resolve(), args.revision, args.assets.resolve() if args.assets else None), indent=2, sort_keys=True) + "\n"
    if args.out:
        args.out.write_text(data)
    print(data, end="")
