"""Exercise software promotion against real, isolated Git objects."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from engineering.governance import governance as gate


def sha(data):
    return hashlib.sha256(data).hexdigest()


class PromotionTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.git("init", "-q")
        self.git("config", "user.name", "Fixture")
        self.git("config", "user.email", "fixture@example.invalid")
        original = Path(__file__).resolve().parents[2]
        self.plan = json.loads((original / "engineering/governance/iteration.json").read_bytes())
        self.backlog = json.loads((original / "engineering/governance/backlog.json").read_bytes())
        milestone = self.plan["milestone"]
        self.task_ids = [k["id"] for k in self.backlog["tasks"] if k["milestone"] == milestone]
        if "distribution_authorization" in self.plan:
            self.write("engineering/governance/backlog.json", dict(self.backlog, tasks=[
                k for k in self.backlog["tasks"] if k["milestone"] != milestone]))
        self.write("base", b"baseline")
        base = self.commit()
        self.plan["baseline"] = base
        self.plan["defects"] = []
        for name in self.plan["authorities"].values():
            self.write(name, b"fixture authority")
        for task in self.backlog["tasks"]:
            if task["milestone"] == self.plan["milestone"]:
                task["state"] = "REVIEW"
                for name in task["evidence"]:
                    self.write(name, b"fixture evidence")
        self.write("engineering/records/testing/result.txt", b"fixture independent observation")
        if "distribution_authorization" in self.plan:
            self.write("VERSION", self.plan["version"].encode())
            self.authorize("VERIFIED")
        self.write("engineering/governance/iteration.json", self.plan)
        self.write("engineering/governance/backlog.json", self.backlog)
        self.source = self.commit()

    def write(self, name, content):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content if isinstance(content, bytes) else json.dumps(content).encode())

    def git(self, *arguments):
        return subprocess.check_output(["git", *arguments], cwd=self.root, text=True).strip()

    def commit(self):
        self.git("add", ".")
        self.git("commit", "-qm", "test snapshot")
        return self.git("rev-parse", "HEAD")

    def receipt(self, role, revision):
        criteria = [key for key, row in self.plan["criteria"].items() if row["evaluator"] == role]
        if role == "release":
            criteria = ["review", "qa"]
        checks = []
        for criterion in criteria:
            name = gate.receipt_path(self.plan, criterion) if role == "release" else "engineering/records/testing/result.txt"
            checks.append(dict(criterion=criterion, command="fixture run", observed="observed fixture output",
                               evidence=name, sha256=sha((self.root / name).read_bytes())))
        return dict(schema=1, role=role, actor=self.plan["roles"][gate.EVALUATORS[role]], source_revision=revision,
                    outcome="PASS", checks=checks)

    def approve(self):
        for role in ("review", "qa"):
            self.write(gate.receipt_path(self.plan, role), self.receipt(role, self.source))
        first = self.commit()
        self.write(gate.receipt_path(self.plan, "release"), self.receipt("release", first))
        for task in self.backlog["tasks"]:
            if task["milestone"] == self.plan["milestone"]:
                task["state"] = "DONE"
        self.write("engineering/governance/backlog.json", self.backlog)
        return self.commit()

    def gate(self, action):
        return gate.check(self.root, "HEAD", action)

    def authorize(self, state):
        name = self.plan["distribution_authorization"]
        authorization = json.loads((Path(__file__).resolve().parents[2] / name).read_bytes())
        evidence = "engineering/records/testing/fixture-rights.txt"
        self.write(evidence, b"Synthetic decision for this temporary unit-test Git tree only.")
        authorization.update(state=state, evidence={"path": evidence, "sha256": sha((self.root / evidence).read_bytes())}
                             if state == "VERIFIED" else None)
        self.write(name, authorization)

    def test_internal_candidate_still_requires_independent_evidence_and_cannot_be_promoted(self):
        self.authorize("BLOCKED")
        self.source = self.commit()
        with self.assertRaises(ValueError):
            self.gate("internal-candidate")
        self.approve()
        self.assertEqual(self.gate("internal-candidate")["public_distribution"], "BLOCKED")
        with self.assertRaisesRegex(ValueError, "authorization"):
            self.gate("candidate")

    def test_release_accepts_independent_committed_observations(self):
        self.approve()
        self.assertEqual(set(self.gate("release")["accepted"]), set(self.task_ids))

    def test_recovery_requires_rights_and_p2_disposition_before_promotion(self):
        self.authorize("BLOCKED")
        self.commit()
        self.assertEqual(self.gate("validate")["public_distribution"], "BLOCKED")
        for action in ("public-distribution", "candidate", "release"):
            with self.assertRaisesRegex(ValueError, "authorization"):
                self.gate(action)
        self.authorize("VERIFIED")
        self.plan["defects"] = [dict(id="P2-risk", state="INDEPENDENTLY_VERIFIED", severity="P2", task=self.task_ids[0],
                                     problem="fixture problem", evidence="engineering/records/testing/result.txt")]
        self.write("engineering/governance/iteration.json", self.plan)
        self.commit()
        with self.assertRaisesRegex(ValueError, "P2-risk"):
            self.gate("candidate")

    def test_recovery_requires_p3_closure_or_recorded_risk_disposition(self):
        defect = dict(id="P3-risk", state="OPEN", severity="P3", task=self.task_ids[0],
                      problem="fixture problem", evidence="engineering/records/testing/result.txt")
        self.plan["defects"] = [defect]
        self.write("engineering/governance/iteration.json", self.plan)
        self.commit()
        self.assertIn("P3-risk", self.gate("status")["blockers"])
        with self.assertRaisesRegex(ValueError, "P3-risk"):
            self.gate("candidate")

        defect["state"] = "RISK_ACCEPTED"
        self.write("engineering/governance/iteration.json", self.plan)
        self.commit()
        with self.assertRaisesRegex(ValueError, "authorized risk disposition"):
            self.gate("validate")

        defect["disposition"] = "engineering/records/testing/risk-disposition.txt"
        self.write(defect["disposition"], b"Synthetic disposition for the unit-test tree only.")
        self.write("engineering/governance/iteration.json", self.plan)
        self.commit()
        self.assertNotIn("P3-risk", self.gate("validate")["blockers"])

    def test_absent_receipt_missing_evidence_and_spurious_task(self):
        with self.assertRaisesRegex(ValueError, "review.json"):
            self.gate("candidate")
        last = self.backlog["tasks"][-1].copy()
        last.update(id="XP-extra", title="spurious completion", state="DONE", evidence=["missing.md"])
        self.backlog["tasks"].append(last)
        self.write("engineering/governance/backlog.json", self.backlog)
        self.commit()
        with self.assertRaisesRegex(ValueError, "missing.md|uncovered"):
            self.gate("validate")

    def test_review_does_not_follow_symbolic_evidence(self):
        location = self.root / "engineering/records/testing/alias"
        location.symlink_to("result.txt")
        revision = self.commit()
        rec = self.receipt("review", revision)
        rec["checks"][0]["evidence"] = "engineering/records/testing/alias"
        self.write(gate.receipt_path(self.plan, "review"), rec)
        self.commit()
        with self.assertRaisesRegex(ValueError, "regular"):
            self.gate("candidate")

    def test_receipt_rejects_wrong_actor_duplicate_checks_and_corrupt_digest(self):
        for field in ("actor", "duplicate", "digest", "escape"):
            with self.subTest(field=field):
                rec = self.receipt("review", self.source)
                if field == "actor":
                    rec["actor"] = self.plan["roles"]["host_engineer"]
                elif field == "duplicate":
                    rec["checks"].append(rec["checks"][0])
                elif field == "escape":
                    rec["checks"][0]["evidence"] = "../engineering/records"
                else:
                    rec["checks"][0]["sha256"] = "0" * 64
                self.write(gate.receipt_path(self.plan, "review"), rec)
                self.commit()
                with self.assertRaisesRegex(ValueError, "actor|duplicate|digest|path"):
                    self.gate("candidate")

    def test_source_and_task_acceptance_cannot_drift(self):
        approved = self.approve()
        for name, body in [("new.c", b"int changed;"), ("engineering/governance/backlog.json", None)]:
            with self.subTest(name=name):
                self.git("reset", "--hard", approved)
                changed = json.loads(json.dumps(self.backlog))
                changed["tasks"][-1]["acceptance"] = ["relaxed criterion"]
                self.write(name, changed if body is None else body)
                self.commit()
                with self.assertRaisesRegex(ValueError, "changed|drift|reviewed"):
                    self.gate("release")

    def test_distinct_roles_and_software_blocker(self):
        self.plan["defects"] = [dict(id="ERR", state="OPEN", severity="P1", task=self.task_ids[-1],
                                     problem="fixture problem", evidence="engineering/records/testing/result.txt")]
        self.write("engineering/governance/iteration.json", self.plan)
        self.commit()
        with self.assertRaisesRegex(ValueError, "ERR"):
            self.gate("candidate")
        self.plan["roles"]["independent_qa"] = self.plan["roles"]["release_manager"]
        self.write("engineering/governance/iteration.json", self.plan)
        self.commit()
        with self.assertRaisesRegex(ValueError, "independent"):
            self.gate("validate")

    def test_empty_evidence_and_variant_actor_cannot_approve(self):
        self.write("engineering/records/empty", b"  \n")
        base = self.commit()
        rec = self.receipt("review", base)
        rec["checks"][0].update(evidence="engineering/records/empty", sha256=sha(b"  \n"))
        self.write(gate.receipt_path(self.plan, "review"), rec)
        self.commit()
        with self.assertRaisesRegex(ValueError, "empty"):
            self.gate("candidate")
        self.plan["roles"]["independent_qa"] = self.plan["roles"]["host_engineer"] + " "
        self.write("engineering/governance/iteration.json", self.plan)
        self.commit()
        with self.assertRaisesRegex(ValueError, "role"):
            self.gate("validate")

    def test_status_and_done_require_current_evidence_and_local_blocker_resolution(self):
        task = next(t for t in self.backlog["tasks"] if t["id"] == self.task_ids[0])
        task["state"] = "DONE"
        self.write("engineering/governance/backlog.json", self.backlog)
        self.commit()
        with self.assertRaisesRegex(ValueError, "receipt|review.json"):
            self.gate("status")
        self.plan["defects"] = [dict(id="OBS", severity="P1", state="OPEN", problem="fixture failure",
                                     task=task["id"], evidence="engineering/records/testing/result.txt")]
        self.write("engineering/governance/iteration.json", self.plan)
        self.commit()
        with self.assertRaisesRegex(ValueError, "OBS"):
            self.gate("validate")

    def test_stage_can_finish_before_unrelated_tasks_are_reviewed(self):
        task = next(t for t in self.backlog["tasks"] if t["id"] == self.task_ids[0])
        for role in ("review", "qa"):
            rec = self.receipt(role, self.source)
            rec["checks"] = [r for r in rec["checks"] if task["id"] in self.plan["criteria"][r["criterion"]]["tasks"]]
            self.write(gate.stage_receipt_path(self.plan, task["id"], role), rec)
        task["state"] = "DONE"
        self.write("engineering/governance/backlog.json", self.backlog)
        accepted = self.commit()
        self.assertEqual(self.gate("status")["accepted"], [task["id"]])
        with self.assertRaisesRegex(ValueError, "review.json"):
            self.gate("candidate")
        for name in (task["evidence"][0], "new.c", ".github/workflows/changed.yml"):
            with self.subTest(changed=name):
                self.git("reset", "--hard", accepted)
                self.write(name, b"scope changed after signoff")
                self.commit()
                with self.assertRaisesRegex(ValueError, "reviewed inputs changed"):
                    self.gate("status")

    def test_assets_require_correct_revision_scope_inventory_and_two_builds(self):
        revision = self.approve()
        assets = self.root / "assets"
        assets.mkdir()
        qualification = dict(format="xplat-software-qualification-v1", version=self.plan["version"],
                             source_revision=revision, scope="software", records=[{"test": "observed"}],
                             physical_hil="BLOCKED", production="BLOCKED")
        self.write("assets/support-matrix.json", b"{}")

        def seal():
            self.write("assets/qualification.json", qualification)
            names = ("qualification.json", "support-matrix.json")
            sums = "".join(f"{sha((assets / n).read_bytes())}  {n}\n" for n in names).encode()
            self.write("assets/SHA256SUMS", sums)
            build = dict(sha256sums_sha256=sha(sums), inventory_sha256="a" * 64)
            return dict(format="xplat-independent-rebuild-v1", repository="X-Gen-Lab/xplat",
                        source_revision=revision, workflow_run_id="41", builders=dict(first=build, second=build.copy()))

        def verify():
            gate.verify_assets(assets, self.plan, revision, root=self.root)
        receipt = seal()
        self.write("builders.json", receipt)
        with patch.dict(os.environ, XPLAT_REBUILD_RECEIPT=str(self.root / "builders.json"), XPLAT_REBUILD_RUN_ID="41"):
            with patch.dict(os.environ, XPLAT_APPROVAL_REVISION=""):
                with self.assertRaisesRegex(ValueError, "acceptance commit"):
                    verify()
            packet = self.decision_fixture(revision, assets)
            os.environ["XPLAT_APPROVAL_REVISION"] = self.commit_packet(packet)
            verify()
            receipt["builders"]["second"]["inventory_sha256"] = "b" * 64
            self.write("builders.json", receipt)
            with self.assertRaisesRegex(ValueError, "builders"):
                verify()
            self.write("builders.json", seal())
            self.write("assets/extra", b"unlisted")
            with self.assertRaisesRegex(ValueError, "inventory"):
                verify()
            (assets / "extra").unlink()
            self.write("assets/support-matrix.json", b"changed bytes")
            with self.assertRaisesRegex(ValueError, "digest"):
                verify()
            for key, value in (("source_revision", self.source), ("physical_hil", "PASS"), ("scope", "factory")):
                old = qualification[key]
                qualification[key] = value
                self.write("builders.json", seal())
                with self.assertRaisesRegex(ValueError, "qualification"):
                    verify()
                qualification[key] = old

    def commit_packet(self, packet):
        self.write(f"engineering/records/governance/v{self.plan['version']}/acceptance.json", packet)
        return self.commit()

    def decision_fixture(self, revision, assets):
        # Deliberately synthetic, scoped to the temporary Git repository.
        rows = {}
        for role in gate.ACCEPTANCES:
            record = f"engineering/records/testing/{role}-fixture.txt"
            raw = b"unit-test fixture only " + role.encode()
            self.write(record, raw)
            rows[role] = dict(candidate_commit=revision, candidate_tree=self.git("rev-parse", revision + "^{tree}"),
                              asset_manifest_digest=sha(gate.asset_manifest(assets)), review_scope="test fixture",
                              qualification_scope="software", approver="test-" + role,
                              decision="APPROVED", decision_date="2001-01-01",
                              evidence=dict(path=record, sha256=sha(raw)))
        return dict(version=self.plan["version"], repository="X-Gen-Lab/xplat", workflow_run_id="41",
                    sha256sums_digest=sha((assets / "SHA256SUMS").read_bytes()), acceptances=rows,
                    distribution_authorization="APPROVED", supply_chain="ACCEPTED", release_authorization="APPROVED",
                    residual_risks=[])

    def test_later_decisions_are_bound_to_the_actual_candidate_and_builds(self):
        revision = self.approve()
        assets = self.root / "assets"
        self.write("assets/fixture", b"fixture")
        self.write("assets/SHA256SUMS", b"fixture manifest")
        for key, value in (("candidate_commit", self.source), ("candidate_tree", "f" * 40),
                           ("asset_manifest_digest", "0" * 64), ("decision", "PENDING"),
                           ("qualification_scope", "physical"), ("approver", "test-reviewer"),
                           ("decision_date", "2999-01-01"),
                           ("evidence", {"path": "VERSION", "sha256": "f" * 64})):
            packet = self.decision_fixture(revision, assets)
            packet["acceptances"]["qa"][key] = value
            with self.subTest(key=key), patch.dict(os.environ, XPLAT_APPROVAL_REVISION=self.commit_packet(packet)):
                with self.assertRaises(ValueError):
                    gate.verify_acceptance(self.root, revision, self.plan["version"], assets, "41")
        for key, value in (("distribution_authorization", "PENDING"), ("release_authorization", "PENDING"),
                           ("supply_chain", "BLOCKED"), ("workflow_run_id", "42"), ("sha256sums_digest", "e" * 64),
                           ("residual_risks", [{"id": "fixture", "owner": "test", "decision": "ACCEPTED",
                                                "expires": "2000-01-01"}])):
            packet = self.decision_fixture(revision, assets)
            packet[key] = value
            with self.subTest(key=key), patch.dict(os.environ, XPLAT_APPROVAL_REVISION=self.commit_packet(packet)):
                with self.assertRaises(ValueError):
                    gate.verify_acceptance(self.root, revision, self.plan["version"], assets, "41")
