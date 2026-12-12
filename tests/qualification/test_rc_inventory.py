import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
CLI = ROOT / "engineering/release/rc_inventory.py"
VARIANTS = ("host-demo", "host-runtime", "avr-demo", "avr-runtime", "g474-bare-demo",
            "g474-freertos-demo", "g474-freertos-runtime")
KERNEL = "platform/dependencies/cache/FreeRTOS-Kernel-V11.1.0.tar.gz"


def sha(data):
    return hashlib.sha256(data).hexdigest()


class InventoryTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        base = Path(temp.name)
        self.repo, self.assets, self.doc = base / "repo", base / "assets", base / "rc.spdx.json"
        self.repo.mkdir()
        self.git("init", "-q")
        self.git("config", "user.name", "Test")
        self.git("config", "user.email", "test@localhost")
        for file in (KERNEL, "licenses/FreeRTOS-Kernel.txt", "platform/components/frame.demo/component.json"):
            (self.repo / file).parent.mkdir(parents=True)
            source = ("tests/fixtures/history/frame-demo.json"
                      if file.endswith("frame.demo/component.json") else file)
            shutil.copyfile(ROOT / source, self.repo / file)
        rows = []
        for variant in VARIANTS:
            target, mode = variant.rsplit("-", 1)
            identity = {"target": target, "variant": mode}
            sources, cfg = {}, {}
            if "freertos" in variant:
                sources[KERNEL] = sha((self.repo / KERNEL).read_bytes())
            if variant == "host-demo":
                name = "platform/components/frame.demo/component.json"
                sources[name] = sha((self.repo / name).read_bytes())
                cfg["resolution"] = {"components": {"frame.demo": "0.1.0"}}
            out = self.assets / variant
            out.mkdir(parents=True)
            (out / "app.bin").write_bytes(variant.encode())
            artifacts = {"app.bin": sha(variant.encode())}
            lock = {"format": "xplat-target-lock-v1", "identity": identity, "configuration": cfg,
                    "sources": sources, "tools": {}, "artifacts": artifacts}
            lockdata = json.dumps(lock).encode()
            (out / "target.lock").write_bytes(lockdata)
            record = self.repo / "engineering/records/xp011-integrated" / variant
            record.mkdir(parents=True)
            (record / "target.lock").write_bytes(lockdata)
            rows.append({"variant": variant, "identity": identity, "artifacts": artifacts, "lock_sha256": sha(lockdata)})
        (self.repo / "engineering/records/xp011-integrated/replay.json").write_text(json.dumps(rows))
        self.git("add", ".")
        self.git("commit", "-qm", "fixture")

    def git(self, *args):
        return subprocess.check_output(["git", *args], cwd=self.repo).decode().strip()

    def invoke(self, mode, *extra, expect=0):
        r = subprocess.run([sys.executable, str(CLI), mode, "--repo", str(self.repo), "--assets", str(self.assets),
                            "--document", str(self.doc), *extra], capture_output=True, text=True)
        self.assertEqual(r.returncode, expect, (r.stdout, r.stderr))
        return r.stdout + r.stderr

    def test_deterministic_inventory_and_kernel_edges(self):
        self.invoke("generate")
        original = self.doc.read_bytes()
        self.invoke("generate")
        self.assertEqual(original, self.doc.read_bytes())
        self.invoke("verify")
        d = json.loads(original)
        self.assertEqual(d["spdxVersion"], "SPDX-2.3")
        pkgs = {p["name"]: p for p in d["packages"]}
        self.assertEqual(pkgs["FreeRTOS-Kernel"]["licenseDeclared"], "MIT")
        self.assertEqual(pkgs["frame.demo"]["licenseDeclared"], "NOASSERTION")
        edges = [r for r in d["relationships"] if r["relatedSpdxElement"] == pkgs["FreeRTOS-Kernel"]["SPDXID"]
                 and r["relationshipType"] == "DEPENDS_ON"]
        self.assertEqual(len(edges), 2)
        self.assertEqual(self.git("rev-parse", "HEAD"), pkgs["XPlat sources"]["versionInfo"])

    def test_committed_preview_evidence_can_be_selected(self):
        self.git("mv", "engineering/records/xp011-integrated", "engineering/records/preview-targets")
        self.git("commit", "-qm", "archive next engineering build")
        self.invoke("generate", "--report-dir", "engineering/records/preview-targets")
        self.invoke("verify", "--report-dir", "engineering/records/preview-targets")
        self.assertIn("unsafe", self.invoke("verify", "--report-dir", "../preview-targets", expect=1))

    def test_changed_payload_or_lock_blocks_publication(self):
        for name in ("app.bin", "target.lock"):
            path = self.assets / "avr-demo" / name
            before = path.read_bytes()
            path.write_bytes(b"changed")
            self.assertIn("mismatch", self.invoke("generate", expect=1))
            self.assertFalse(self.doc.exists())
            path.write_bytes(before)

    def test_document_drift_and_source_snapshot_drift(self):
        self.invoke("generate")
        original = self.doc.read_bytes()
        doc = json.loads(original)
        doc["creationInfo"]["creators"] = ["Person: Sample"]
        self.doc.write_text(json.dumps(doc))
        self.assertIn("document mismatch", self.invoke("verify", expect=1))
        self.doc.write_bytes(original)
        (self.repo / "platform/components/frame.demo/component.json").write_text("{}")
        self.git("commit", "-qam", "change source")
        self.assertIn("source digest mismatch", self.invoke("generate", expect=1))
        self.assertEqual(self.doc.read_bytes(), original)

    def test_extra_asset_requires_fixed_source_and_verified_hash(self):
        commit = self.git("rev-parse", "HEAD")
        extra = self.assets / "extras/boot.bin"
        extra.parent.mkdir()
        extra.write_bytes(b"fixture boot")
        meta = self.assets.parent / "extra.json"
        entry = {"name": "G4 test Boot", "file": "extras/boot.bin", "sha256": sha(extra.read_bytes()),
                 "source_repository": "https://github.com/X-Gen-Lab/xplat", "source_commit": commit,
                 "source_path": "platform/components/frame.demo/component.json"}
        meta.write_text(json.dumps([entry]))
        self.invoke("generate", "--extra-manifest", str(meta))
        p = next(p for p in json.loads(self.doc.read_text())["packages"] if p["name"] == entry["name"])
        self.assertEqual(p["licenseDeclared"], "NOASSERTION")
        entry["source_commit"] = "main"
        meta.write_text(json.dumps([entry]))
        self.assertIn("immutable", self.invoke("generate", "--extra-manifest", str(meta), expect=1))
        entry["source_commit"] = commit
        entry["sha256"] = "f" * 64
        meta.write_text(json.dumps([entry]))
        self.assertIn("digest mismatch", self.invoke("generate", "--extra-manifest", str(meta), expect=1))
