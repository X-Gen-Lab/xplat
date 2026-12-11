import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
TOOL = ROOT / "engineering/quality/check_gates.py"
TARGETS = ("avr", "g474-bare", "g474-freertos", "esp32s3")


def sha(data):
    return hashlib.sha256(data).hexdigest()


class QualificationTests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.directory = Path(scratch.name)
        self.backlog = json.loads((ROOT / "engineering/governance/backlog.json").read_text())
        for task in self.backlog["tasks"]:
            if not task["id"].startswith("XP-") or task["milestone"].startswith("V04"):
                task["state"] = "TODO"
                continue
            task["state"] = "done" if int(task["id"][3:]) <= 6 else "planned"
        self.record = {"schema": 1, "facts": {"legacy": "not_designed", "bench": "unavailable"},
                       "backlog_sha256": None, "legacy_decision": None, "bench_scope": None, "runs": [], "release": None}
        self.extra = []

    def state(self, task_id, state):
        next(t for t in self.backlog["tasks"] if t["id"] == task_id)["state"] = state

    def file(self, name, content):
        path = self.directory / name
        path.write_bytes(content)
        return {"file": name, "sha256": sha(content)}

    def write_inputs(self):
        backlog = self.directory / "backlog.json"
        backlog.write_text(json.dumps(self.backlog))
        if self.extra:
            self.record["backlog_sha256"] = sha(backlog.read_bytes())
        (self.directory / "qualification.json").write_text(json.dumps(self.record))

    def check(self, *args, write=True):
        if write:
            self.write_inputs()
        result = subprocess.run([sys.executable, str(TOOL), "--backlog", "backlog.json",
                                 "--record", "qualification.json", "--evidence-root", ".",
                                 *self.extra, *args], cwd=self.directory, capture_output=True, text=True,
                                env={k: v for k, v in os.environ.items() if not k.startswith("XPLAT_GATE_")})
        return result.returncode, result.stdout + result.stderr

    def test_current_preview_and_production(self):
        status, text = self.check()
        self.assertEqual(status, 0, text)
        self.assertIn("production: BLOCKED", text)
        status, text = self.check("--production")
        self.assertNotEqual(status, 0)
        self.assertIn("XP-028", text)

    def test_incomplete_dependency_rejected_in_ci(self):
        self.state("XP-009", "done")
        status, text = self.check()
        self.assertNotEqual(status, 0)
        self.assertIn("XP-009 requires XP-007", text)

    def test_new_product_scope_is_an_engineering_decision(self):
        self.state("XP-007", "done")
        decision = self.file("scope.md", b"New product, reference v1, no legacy peers.")
        self.record["legacy_decision"] = {"kind": "new_design", "scope": "robot v1",
                                          "authority": "project lead", "decision": decision}
        status, text = self.check()
        self.assertEqual(status, 0, text)
        self.assertIn("production: BLOCKED", text)
        self.record["facts"]["legacy"] = "identified"
        self.record["legacy_decision"]["kind"] = "historical"
        status, text = self.check()
        self.assertNotEqual(status, 0)
        self.assertIn("signature", text)

    def run_record(self, xp, target, firmware, report):
        return {"task": xp, "target": target, "kind": "physical", "serial": "unit-" + target.split("-")[0],
                "revision": "pcb-r2", "fixture": "bench-2", "instrument": "probe-11",
                "authorization": "lab/ticket-42", "firmware": firmware, "report": report}

    def test_model_and_incomplete_physical_records_rejected(self):
        f = self.file("image.bin", b"fixture firmware")
        r = self.file("trace.txt", b"fixture report")
        for field, value in (("kind", "renode"), ("serial", ""), ("instrument", ""),
                             ("firmware", {"file": "image.bin", "sha256": "0" * 64})):
            with self.subTest(field=field):
                entry = self.run_record("XP-008", "avr", f, r)
                entry[field] = value
                self.record["facts"]["bench"] = "available"
                self.record["runs"] = [entry]
                status, text = self.check()
                self.assertNotEqual(status, 0, text)
        self.record["runs"] = []
        self.state("XP-008", "done")
        status, text = self.check()
        self.assertNotEqual(status, 0)
        self.assertIn("XP-008", text)

    def openssl(self, *args):
        return subprocess.check_output(["openssl", *args], cwd=self.directory)

    def complete(self):
        for task in self.backlog["tasks"]:
            if not task["id"].startswith("XP-") or task["milestone"].startswith("V04"):
                task["state"] = "TODO"
                continue
            task["state"] = "done"
        fw = self.file("image.bin", b"fixture firmware")
        proof = self.file("report.txt", b"synthetic test receipt")
        self.record["facts"]["bench"] = "available"
        self.record["legacy_decision"] = {"kind": "new_design", "scope": "test scope",
                                          "authority": "test fixture", "decision": proof}
        self.record["bench_scope"] = proof
        for xp in ("XP-008", "XP-013", "XP-017", "XP-020", "XP-021", "XP-022", "XP-023",
                   "XP-024", "XP-025", "XP-027"):
            for target in TARGETS:
                run = self.run_record(xp, target, fw, proof)
                if xp == "XP-027":
                    run["candidate_sha256"] = sha(b"test candidate")
                self.record["runs"].append(run)
        self.record["release"] = {"authority": "test fixture", "approval": proof,
                                  "artifact": self.file("release.bin", b"test candidate")}
        self.openssl("genpkey", "-algorithm", "Ed25519", "-out", "private.pem")
        self.openssl("pkey", "-in", "private.pem", "-pubout", "-out", "public.pem")
        pin = sha(self.openssl("pkey", "-pubin", "-in", "public.pem", "-outform", "DER"))
        self.extra = ["--signature", "qualification.sig", "--trusted-key", "public.pem", "--key-sha256", pin]
        self.write_inputs()
        self.openssl("pkeyutl", "-sign", "-rawin", "-inkey", "private.pem",
                     "-in", "qualification.json", "-out", "qualification.sig")

    def test_completion_needs_independent_approval(self):
        self.complete()
        self.extra = []
        status, text = self.check("--production", "--artifact", "release.bin", write=False)
        self.assertNotEqual(status, 0)
        self.assertIn("signature", text)

    def test_signed_fixture_is_bound_to_actual_release_and_report(self):
        self.complete()
        status, text = self.check("--production", "--artifact", "release.bin", write=False)
        self.assertEqual(status, 0, text)
        status, text = self.check("--production", "--artifact", "image.bin", write=False)
        self.assertNotEqual(status, 0)
        self.assertIn("artifact", text)
        (self.directory / "report.txt").write_bytes(b"replaced")
        status, text = self.check("--production", "--artifact", "release.bin", write=False)
        self.assertNotEqual(status, 0)
        self.assertIn("digest", text)

    def test_real_board_modes_and_exact_candidate_required(self):
        self.complete()
        for run in self.record["runs"]:
            if run["task"] == "XP-017" and run["target"] == "g474-bare":
                run["serial"] = "different-board"
        status, text = self.check()
        self.assertNotEqual(status, 0)
        self.assertIn("same board", text)
        for run in self.record["runs"]:
            if run["task"] == "XP-017" and run["target"] == "g474-bare":
                run["serial"] = "unit-g474"
            if run["task"] == "XP-027":
                run["candidate_sha256"] = "d" * 64
        status, text = self.check()
        self.assertNotEqual(status, 0)
        self.assertIn("differs from release artifact", text)

    def test_no_historical_claim_without_identified_assets(self):
        self.complete()
        self.record["legacy_decision"]["kind"] = "historical"
        status, text = self.check()
        self.assertNotEqual(status, 0)
        self.assertIn("identified assets", text)

    def test_changed_qualification_and_backlog_rejected(self):
        self.complete()
        self.record["release"]["authority"] = "replacement"
        status, text = self.check("--production", "--artifact", "release.bin")
        self.assertNotEqual(status, 0)
        self.assertIn("signature", text)
        (self.directory / "backlog.json").write_text(json.dumps(self.backlog, indent=2))
        status, text = self.check(write=False)
        self.assertNotEqual(status, 0)
        self.assertIn("backlog", text)
