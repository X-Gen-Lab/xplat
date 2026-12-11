"""Run independent state and evidence checks in a disposable clone. No remote writes."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile


def exercise(source, repo):
    sys.path.insert(0, str(source))
    from tools import governance as gate

    def git(*args):
        return subprocess.check_output(["git", "-C", repo, *args], text=True, stderr=subprocess.PIPE).strip()

    def write(path, data):
        target = repo / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data if isinstance(data, bytes) else (json.dumps(data, indent=2) + "\n").encode())

    def read(path):
        return json.loads((repo / path).read_bytes())

    def commit():
        git("add", "--all")
        git("commit", "-qm", "ephemeral independent test fixture")
        return git("rev-parse", "HEAD")

    def reset():
        git("switch", "--detach", "-fq", base)

    def run(label, action, error=None):
        try:
            actual = gate.check(repo, "HEAD", action)
        except ValueError as failure:
            if error is None or error not in str(failure):
                raise
            print(label, "REJECTED", error)
            return
        if error:
            raise ValueError(f"{label} succeeded but should have rejected: {error}")
        print(label, "ACCEPTED", actual["accepted"])
        return actual

    def sign(role, revision, name, stage=None):
        plan = read(gate.PLAN)
        criteria = {key for key, item in plan["criteria"].items() if item["evaluator"] == role
                    and (stage is None or stage in item["tasks"])}
        if not criteria:
            return
        digest = hashlib.sha256((repo / name).read_bytes()).hexdigest()
        checks = [dict(criterion=key, command="synthetic fixture", observed="controlled fixture observation",
                       evidence=name, sha256=digest) for key in sorted(criteria)]
        path = gate.stage_receipt_path(plan, stage, role) if stage else gate.receipt_path(plan, role)
        write(path, dict(schema=1, role=role, actor=plan["roles"][gate.EVALUATORS[role]], outcome="PASS",
                         source_revision=revision, checks=checks))

    def done():
        backlog = read(gate.BACKLOG)
        next(t for t in backlog["tasks"] if t["id"] == "XP-040")["state"] = "DONE"
        write(gate.BACKLOG, backlog)
        commit()

    subprocess.run(["git", "clone", "-q", "--no-local", source, repo], check=True)
    revision = subprocess.check_output(["git", "-C", source, "rev-parse", "HEAD"], text=True).strip()
    git("switch", "--detach", revision)
    git("config", "user.name", "Temporary independent checker test")
    git("config", "user.email", "fixture@example.invalid")
    plan, backlog = read(gate.PLAN), read(gate.BACKLOG)
    plan["roles"] = {key: "fixture-" + key.replace("_", "-") for key in plan["roles"]}
    plan["defects"] = []
    for authority in plan["authorities"].values():
        if not (repo / authority).is_file():
            write(authority, b"fixture authority\n")
    for task in backlog["tasks"]:
        if task["milestone"] == plan["milestone"]:
            task["state"] = "REVIEW"
            for name in task["evidence"]:
                if not (repo / name).is_file():
                    write(name, b"fixture task evidence\n")
    blank = "evidence/independent-fixture-empty.txt"
    proof = "evidence/independent-fixture-observation.txt"
    receipt_dir = (repo / gate.receipt_path(plan, "review")).parent
    if receipt_dir.is_dir():
        shutil.rmtree(receipt_dir)  # Only remove previously signed records inside this disposable clone.
    write(blank, b"")
    write(proof, b"controlled synthetic observation\n")
    write(gate.PLAN, plan)
    write(gate.BACKLOG, backlog)
    base = commit()

    for extra in (False, True):
        test = read(gate.BACKLOG)
        original = next(item for item in test["tasks"] if item["id"] == "XP-038")
        changed = dict(original, evidence=["evidence/no-observation-at-this-path"])
        if extra:
            test["tasks"].append(dict(changed, id="XP-999", title="temporary independent task", depends_on=[]))
        else:
            original.update(changed)
        write(gate.BACKLOG, test)
        commit()
        run("invented DONE" if extra else "archived evidence drift", "validate",
            "uncovered completed historical task" if extra else "reviewed historical evidence changed")
        reset()

    for suffix, error in (("", "independent actors"), (" ", "invalid role table")):
        updated = read(gate.PLAN)
        updated["roles"]["independent_qa"] = updated["roles"]["embedded_engineer"] + suffix
        write(gate.PLAN, updated)
        commit()
        run("same implementation and QA identity", "validate", error)
        reset()

    for role in ("review", "qa"):
        sign(role, base, blank)
    commit()
    run("zero-byte independent evidence", "candidate", "empty independent evidence")
    reset()
    done()
    for action in ("status", "validate"):
        run("unreviewed DONE", action, "review.json")
    reset()
    for role in ("review", "qa"):
        sign(role, base, proof)
    commit()
    run("complete fixture controls", "candidate")
    write("docs/vision.md", b"changed after review\n")
    commit()
    run("post-review settled input drift", "candidate", "reviewed inputs changed")
    reset()

    plan["defects"] = [dict(id="R-FIXTURE", severity="P1", state="OPEN", task="XP-040", evidence=proof,
                            problem="synthetic known blocking issue")]
    write(gate.PLAN, plan)
    blocked = commit()
    for role in ("review", "qa"):
        sign(role, blocked, proof)
    done()
    for action in ("validate", "candidate"):
        run("open P1 on completed task", action, "open blockers")
    reset()

    for role in ("review", "qa"):
        sign(role, base, proof, stage="XP-040")
    done()
    state = run("one independently accepted stage", "status")
    if state["accepted"] != ["XP-040"] or "XP-041" not in state["actionable"]:
        raise ValueError("the first stage failed to unlock its successor")
    run("single stage cannot sign an entire candidate", "candidate", "review.json")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[3])
    with tempfile.TemporaryDirectory(prefix="xplat-independent-gate-") as work:
        exercise(parser.parse_args().root.resolve(), Path(work) / "fixture")
