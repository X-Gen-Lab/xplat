#!/usr/bin/env python3
"""Check the work graph and promote exactly the reviewed software and artifacts."""
import argparse
from datetime import date, datetime, timezone
from functools import lru_cache
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import subprocess
import sys

if __package__:
    from . import github_plan
else:
    import github_plan


ROOT = Path(__file__).resolve().parents[2]
PLAN = "engineering/governance/iteration.json"
BACKLOG = "engineering/governance/backlog.json"
EVALUATORS = {"review": "independent_reviewer", "qa": "independent_qa", "release": "release_manager"}
ROLES = {"chief_architect", "host_engineer", "embedded_engineer", "hardware_engineer", "component_engineer",
         "documentation_engineer", "devops_engineer", *EVALUATORS.values()}
DIGEST = re.compile(r"[0-9a-f]{64}")
COMMIT = re.compile(r"[0-9a-f]{40}")
RECOVERY_STATES = {"OPEN", "REPRODUCED", "ROOT_CAUSE_CONFIRMED", "FIXED", "REGRESSION_PASSED",
                   "INDEPENDENTLY_VERIFIED", "CLOSED", "BLOCKED", "RISK_ACCEPTED"}
require = github_plan.fail_unless


def sha(data):
    return hashlib.sha256(data).hexdigest()


def decode(data):
    return json.loads(data, object_pairs_hook=github_plan.unique_keys)


def git(root, *args):
    result = subprocess.run(["git", *args], cwd=root, capture_output=True)
    require(not result.returncode, result.stderr.decode(errors="replace").strip() or f"Git check failed: {args[0]}")
    return result.stdout


def relative(name):
    require(isinstance(name, str) and name and not any(c in name for c in ("\\", ":", "\x00", "\n", "\r")),
            f"invalid repository path: {name!r}")
    path = PurePosixPath(name)
    require(path.parts and path.as_posix() == name and not path.is_absolute() and ".." not in path.parts,
            f"invalid repository path: {name!r}")
    return name


class Tree:
    """A read-only Git tree. Cache its regular blob index, including mode and exact names."""
    def __init__(self, root, revision):
        self.root = root
        self.revision = git(root, "rev-parse", "--verify", "--end-of-options", f"{revision}^{{commit}}").decode().strip()
        self.files = {}
        for entry in git(root, "ls-tree", "-rz", self.revision).split(b"\0"):
            if entry:
                meta, name = entry.split(b"\t", 1)
                mode, _, oid = meta.split()
                self.files[name.decode()] = (mode, oid.decode())

    def read(self, name):
        relative(name)
        require(name in self.files, f"missing evidence or authority at {self.revision}: {name}")
        mode, oid = self.files[name]
        require(mode in (b"100644", b"100755"), f"regular file required: {name}")
        return self.blob(oid)

    @lru_cache(maxsize=256)
    def blob(self, oid):
        return git(self.root, "cat-file", "blob", oid)

    def data(self, name):
        return decode(self.read(name))


def receipt_path(plan, role):
    version = plan["version"] if "distribution_authorization" in plan else ".".join(plan["version"].split(".")[:2])
    return f"engineering/records/governance/v{version}/{role}.json"


def stage_receipt_path(plan, task, role):
    return str(PurePosixPath(receipt_path(plan, role)).parent / "stages" / task / (role + ".json"))


def distribution_authorization(tree, plan):
    """Read the rights decision committed with this candidate."""
    path = plan.get("distribution_authorization")
    if path is None:
        return None  # Historical releases were governed by their own published policy.
    decision = tree.data(path)
    require(set(decision) == {"schema", "state", "public_scope", "decision", "evidence"} and
            decision["schema"] == 1 and decision["state"] in {"BLOCKED", "VERIFIED"} and
            decision["public_scope"] == "public software and downstream product redistribution" and
            isinstance(decision["decision"], str) and decision["decision"].strip(),
            "invalid public distribution decision")
    evidence = decision["evidence"]
    if decision["state"] == "VERIFIED":
        require(isinstance(evidence, dict) and set(evidence) == {"path", "sha256"} and
                tree.read(evidence["path"]).strip() and sha(tree.read(evidence["path"])) == evidence["sha256"],
                "verifiable rights-holder decision required")
    else:
        require(evidence is None, "blocked authorization cannot cite verified rights")
    return decision["state"]


def same_reviewed_content(source, selected, plan, stages=()):
    git(selected.root, "merge-base", "--is-ancestor", source.revision, selected.revision)
    if source.revision == selected.revision:
        return
    allowed = {receipt_path(plan, role) for role in EVALUATORS}
    allowed.update(stage_receipt_path(plan, task, role) for task in stages for role in ("review", "qa"))
    differences = {name for name in source.files.keys() | selected.files.keys()
                   if source.files.get(name) != selected.files.get(name)} - allowed
    require(not differences - {BACKLOG}, "reviewed inputs changed: " + ", ".join(sorted(differences - {BACKLOG})))
    if BACKLOG in differences:
        before, after = source.data(BACKLOG), selected.data(BACKLOG)
        rows = after["tasks"]
        require(source.files[BACKLOG][0] == selected.files[BACKLOG][0] and len(before["tasks"]) == len(rows),
                "reviewed backlog changed")
        for old, current in zip(before["tasks"], rows):
            if (old["milestone"] == plan["milestone"] and old["state"] == "REVIEW"
                    and current["state"] == "DONE"):
                old["state"] = "DONE"
        require(before == after, "reviewed backlog acceptance, dependency or status changed")


def policy(tree, previous):
    plan, backlog = tree.data(PLAN), tree.data(BACKLOG)
    _, all_tasks, order = github_plan.validate(backlog)
    require(plan["schema"] == 1 and re.fullmatch(r"\d+\.\d+\.\d+", plan["version"]), "invalid software iteration")
    if tuple(map(int, plan["version"].split("."))) >= (0, 4, 1):
        require(plan.get("distribution_authorization") == "engineering/governance/distribution-authorization.json",
                "software iteration is missing its distribution authorization")
    recovery = distribution_authorization(tree, plan) is not None
    if recovery:
        require(tree.read("VERSION").decode("ascii").strip() == plan["version"],
                "software iteration version differs from VERSION")
    roles = plan["roles"]
    require(set(roles) == ROLES and all(isinstance(p, str) and re.fullmatch(r"[a-z][a-z0-9._-]*", p) for p in roles.values()), "invalid role table")
    judges = [roles[role] for role in EVALUATORS.values()]
    implementers = {v for k, v in roles.items() if k not in EVALUATORS.values()}
    require(len(set(judges)) == 3 and not implementers.intersection(judges), "independent actors must be distinct")
    expected = {"agent", "master", "vision", "principles", "architecture", "standards", "roadmap", "decisions",
                "workflow", "dag", "product_qualification"}
    require(set(plan["authorities"]) == expected, "invalid authority table")
    for name in plan["authorities"].values():
        require(tree.read(name).strip(), f"empty authority: {name}")
    scope = plan["qualification_scope"]
    require(scope["software"] and scope["physical_hil"] == scope["production"] == "BLOCKED"
            and scope["prerequisites"] == plan["authorities"]["product_qualification"], "invalid qualification scope")
    require(COMMIT.fullmatch(plan["baseline"]) and plan["baseline"] != tree.revision, "invalid baseline revision")
    base = previous(plan["baseline"])
    git(tree.root, "merge-base", "--is-ancestor", base.revision, tree.revision)
    tasks = {k: all_tasks[k] for k in order if all_tasks[k]["milestone"] == plan["milestone"]}
    require(tasks, "empty milestone")
    # Keep the evidence behind accepted, archived software claims intact. Original product
    # qualifications have a separate authenticated path in check_gates.py.
    if BACKLOG in base.files:
        _, historical, _ = github_plan.validate(base.data(BACKLOG))
        for key, task in all_tasks.items():
            if key in tasks or not github_plan.completed(task):
                continue
            old = historical.get(key)
            require(old is not None, f"uncovered completed historical task: {key}")
            if github_plan.completed(old):
                require(old == task, f"reviewed historical evidence changed: {key}")
            else:
                require(key in {f"XP-{n:03d}" for n in range(1, 29)}, f"uncovered completed historical task: {key}")
    covered = set()
    for key, criterion in plan["criteria"].items():
        require(re.fullmatch("[a-z][a-z_]*", key) and criterion["evaluator"] in ("review", "qa")
                and criterion["condition"].strip() and criterion["tasks"] and set(criterion["tasks"]) <= tasks.keys(),
                f"invalid criterion: {key}")
        covered.update(criterion["tasks"])
    require(covered == tasks.keys(), f"uncovered tasks: {sorted(tasks.keys() - covered)}")
    for task in tasks.values():
        if task["state"] in {"REVIEW", "DONE"}:
            for name in task["evidence"]:
                require(tree.read(name).strip(), f"empty task evidence: {name}")
        if task["state"] == "DONE":
            require(all(github_plan.completed(all_tasks[k]) for k in task["depends_on"]),
                    f"incomplete dependency for {task['id']}")
    seen = set()
    for item in plan["defects"]:
        require(item["id"] not in seen and item["severity"] in {"P0", "P1", "P2", "P3"}
                and item["state"] in (RECOVERY_STATES if recovery else {"OPEN", "CLOSED"})
                and item["problem"].strip() and item["task"] in tasks,
                f"invalid defect: {item['id']}")
        require(tree.read(item["evidence"]).strip(), f"missing defect evidence: {item['id']}")
        if item["state"] == "RISK_ACCEPTED":
            disposition = item.get("disposition")
            require(item["severity"] in {"P2", "P3"} and disposition and tree.read(disposition).strip(),
                    f"missing authorized risk disposition: {item['id']}")
        seen.add(item["id"])
    return plan, tasks, all_tasks


def receipt(role, tree, plan, get_tree, task=None, stages=()):
    path = stage_receipt_path(plan, task["id"], role) if task else receipt_path(plan, role)
    doc = tree.data(path)
    require(set(doc) == {"schema", "role", "actor", "source_revision", "outcome", "checks"} and doc["schema"] == 1
            and doc["role"] == role and doc["outcome"] == "PASS", f"invalid {role} receipt")
    require(doc["actor"] == plan["roles"][EVALUATORS[role]], f"wrong {role} actor")
    require(COMMIT.fullmatch(doc["source_revision"]), f"invalid {role} source revision")
    source = get_tree(doc["source_revision"])
    same_reviewed_content(source, tree, plan, stages)
    expected = ({"review", "qa"} if role == "release" else
                {k for k, row in plan["criteria"].items() if row["evaluator"] == role
                 and (not task or task["id"] in row["tasks"])})
    seen = set()
    for row in doc["checks"]:
        key = row["criterion"]
        require(key in expected and key not in seen, f"unexpected or duplicate {role} check: {key}")
        require(set(row) == {"criterion", "command", "observed", "evidence", "sha256"} and row["command"].strip()
                and row["observed"].strip(), f"missing observation: {key}")
        name = relative(row["evidence"])
        if role == "release":
            require(name == receipt_path(plan, key) and tree.read(name) == source.read(name),
                    f"reviewed {key} receipt changed")
        else:
            require(name.startswith("engineering/records/") and not name.startswith("engineering/records/governance/"),
                    f"independent evidence path required: {name}")
        body = source.read(name)
        require(body.strip(), f"empty independent evidence: {key} ({name})")
        require(sha(body) == row["sha256"], f"evidence digest mismatch: {key} ({name})")
        seen.add(key)
    require(seen == expected and seen, f"missing {role} checks: {sorted(expected - seen)}")


def check(root, revision, action):
    @lru_cache(maxsize=8)
    def at(ref):
        return Tree(root, ref)
    tree = at(revision)
    plan, tasks, all_tasks = policy(tree, at)
    rights = distribution_authorization(tree, plan)
    if action == "public-distribution":
        require(rights == "VERIFIED", "public software distribution authorization is blocked or unavailable")
        return {"revision": tree.revision, "version": plan["version"], "public_distribution": rights}
    done = [key for key, task in tasks.items() if task["state"] == "DONE"]
    if rights is None:
        open_blockers = [d["id"] for d in plan["defects"] if d["state"] == "OPEN" and d["severity"] in ("P0", "P1")]
    else:
        open_blockers = [d["id"] for d in plan["defects"] if d["state"] not in {"CLOSED", "RISK_ACCEPTED"}]
    blocked_done = [d["id"] for d in plan["defects"] if d["id"] in open_blockers and d["task"] in done]
    require(not blocked_done, f"completed tasks have open blockers: {blocked_done}")
    roles = set()
    if action in {"status", "validate"}:
        for key in done:
            applicable = {row["evaluator"] for row in plan["criteria"].values() if key in row["tasks"]}
            for role in sorted(applicable, key=tuple(EVALUATORS).index):
                if len(done) < len(tasks) and stage_receipt_path(plan, key, role) in tree.files:
                    receipt(role, tree, plan, at, tasks[key], tasks)
                else:
                    roles.add(role)
    if action in {"internal-candidate", "candidate", "release"}:
        if action != "internal-candidate":
            require(rights in {None, "VERIFIED"}, "public software distribution authorization BLOCKED")
        require(not open_blockers, f"open software blockers: {open_blockers}")
        required = {"REVIEW", "DONE"} if action != "release" else {"DONE"}
        require(all(t["state"] in required for t in tasks.values()), f"tasks outside required states {sorted(required)}")
        roles.update(("review", "qa"))
    if action == "release" or (action in {"status", "validate"} and len(done) == len(tasks)):
        roles.add("release")
    for role in EVALUATORS:
        if role in roles:
            receipt(role, tree, plan, at)
    return dict(revision=tree.revision, version=plan["version"], scope="software", action=action, accepted=done,
                public_distribution=rights,
                tasks={k: t["state"] for k, t in tasks.items()}, blockers=open_blockers,
                actionable=[k for k, t in tasks.items() if t["state"] not in {"DONE", "BLOCKED"}
                            and all(github_plan.completed(all_tasks[p]) for p in t["depends_on"])],
                physical_hil=plan["qualification_scope"]["physical_hil"], production=plan["qualification_scope"]["production"])


ACCEPTANCES = {"architect", "reviewer", "qa", "release_manager", "project_owner"}


def asset_manifest(directory):
    """Canonical, detached identity of the payloads. SHA256SUMS has its own commitment."""
    rows = [{"name": path.name, "size": path.stat().st_size, "sha256": sha(path.read_bytes())}
            for path in sorted(directory.iterdir()) if path.name != "SHA256SUMS"]
    return (json.dumps(rows, sort_keys=True, separators=(",", ":")) + "\n").encode()


def verify_acceptance(root, revision, version, assets, run):
    """Check the later, reviewed decision tree against the exact bytes being promoted.

    The protected main workflow supplies the evidence commit. Its approval and
    the approvers' authority must be confirmed by the project, not by this parser.
    """
    evidence = os.environ.get("XPLAT_APPROVAL_REVISION", "")
    require(COMMIT.fullmatch(evidence) and revision != evidence, "later acceptance commit required")
    git(root, "merge-base", "--is-ancestor", revision, evidence)
    tree = Tree(root, evidence)
    doc = tree.data(f"engineering/records/governance/v{version}/acceptance.json")
    identity = {"candidate_commit": revision, "candidate_tree": git(root, "rev-parse", revision + "^{tree}").decode().strip(),
                "asset_manifest_digest": sha(asset_manifest(assets))}
    require(doc["version"] == version and doc["repository"] == "X-Gen-Lab/xplat"
            and doc["sha256sums_digest"] == sha((assets / "SHA256SUMS").read_bytes())
            and doc["workflow_run_id"] == run, "approval does not identify these builds")
    require(doc["distribution_authorization"] == "APPROVED" and doc["supply_chain"] == "ACCEPTED"
            and doc["release_authorization"] == "APPROVED", "outstanding project decisions")
    today = datetime.now(timezone.utc).date()
    require(isinstance(doc["residual_risks"], list), "invalid residual risks")
    for risk in doc["residual_risks"]:
        require(risk["owner"].strip() and risk["id"].strip() and risk["decision"] == "ACCEPTED"
                and date.fromisoformat(risk["expires"]) >= today, "expired or undecided risk")
    dispositions = {d["id"] for d in Tree(root, revision).data(PLAN)["defects"] if d["state"] == "RISK_ACCEPTED"}
    require({d["id"] for d in doc["residual_risks"]} == dispositions
            and len(dispositions) == len(doc["residual_risks"]), "risk disposition differs from candidate")
    rows = doc["acceptances"]
    require(isinstance(rows, dict) and set(rows) == ACCEPTANCES, "missing approval role")
    actors = {}
    for role, row in rows.items():
        require(all(row[key] == value for key, value in identity.items()), f"{role} approval identity mismatch")
        require(row["decision"] == "APPROVED" and row["qualification_scope"] == "software"
                and row["review_scope"].strip() and row["approver"].strip()
                and date.fromisoformat(row["decision_date"]) <= today, f"missing or invalid {role} approval")
        actors[role] = row["approver"].strip().casefold()
        record = row["evidence"]
        body = tree.read(record["path"])
        require(body.strip() and sha(body) == record["sha256"], f"unverified {role} decision evidence")
    require(len({actors[r] for r in ("architect", "reviewer", "qa", "release_manager")}) == 4,
            "engineering acceptance roles must be independent")


def verify_assets(directory, plan, revision, *, root=ROOT):
    require(directory.is_dir() and not directory.is_symlink(), "missing regular asset directory")
    files = {}
    for member in directory.iterdir():
        require(member.is_file() and not member.is_symlink(), f"invalid asset member: {member.name}")
        files[member.name] = member
    require({"SHA256SUMS", "qualification.json", "support-matrix.json"} <= files.keys(), "missing release inventory")
    sums = files["SHA256SUMS"].read_bytes()
    declared = {}
    for line in sums.decode().splitlines():
        match = re.fullmatch(r"([0-9a-f]{64})  ([A-Za-z0-9][A-Za-z0-9_.+-]*)", line)
        require(match is not None, "invalid release digest line")
        digest, name = match.groups()
        require(name not in declared, f"duplicate release inventory: {name}")
        declared[name] = digest
    require(declared.keys() == files.keys() - {"SHA256SUMS"}, "release inventory differs from asset directory")
    for name, digest in declared.items():
        require(sha(files[name].read_bytes()) == digest, f"asset digest mismatch: {name}")
    q = decode(files["qualification.json"].read_bytes())
    require(q["format"] == "xplat-software-qualification-v1" and q["source_revision"] == revision
            and q["version"] == plan["version"] and q["scope"] == "software" and q["records"]
            and q["physical_hil"] == q["production"] == "BLOCKED", "qualification identity, scope or results mismatch")
    name = os.environ.get("XPLAT_REBUILD_RECEIPT", "")
    run = os.environ.get("XPLAT_REBUILD_RUN_ID", "")
    require(name and re.fullmatch(r"[1-9][0-9]*", run), "trusted independent rebuild receipt and run ID required")
    build = decode(Path(name).read_bytes())
    require(build["format"] == "xplat-independent-rebuild-v1" and build["repository"] == "X-Gen-Lab/xplat"
            and build["source_revision"] == revision and str(build["workflow_run_id"]) == run,
            "independent build provenance mismatch")
    pair = build["builders"]
    require(set(pair) == {"first", "second"} and pair["first"] == pair["second"], "independent builders disagree")
    first = pair["first"]
    require(set(first) == {"sha256sums_sha256", "inventory_sha256"} and DIGEST.fullmatch(first["inventory_sha256"])
            and first["sha256sums_sha256"] == sha(sums), "independent builders do not identify these assets")
    verify_acceptance(root, revision, plan["version"], directory, run)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    for name in ("status", "validate", "internal-candidate", "candidate", "release", "public-distribution"):
        p = sub.add_parser(name)
        p.add_argument("--revision", default="HEAD", help="committed Git tree to check")
        if name == "release":
            p.add_argument("--assets", type=Path, required=True)
    args = parser.parse_args()
    try:
        if args.action == "release":
            # All public promotion paths use the full distribution and provenance verifier.
            command = [sys.executable, str(ROOT / "engineering/release/software_release.py"), "--revision", args.revision,
                       "--verify", str(args.assets)]
            sys.exit(subprocess.run(command).returncode)
        result = check(ROOT, args.revision, args.action)
        print(json.dumps(result, indent=2, ensure_ascii=False))
    except (KeyError, TypeError, AttributeError, ValueError, OSError) as err:
        parser.exit(1, f"Rejected: {err}\n")


if __name__ == "__main__":
    main()
