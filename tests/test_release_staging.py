"""Exercise the program embedded in the write-only draft staging job offline."""
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from textwrap import dedent
import unittest


WORKFLOW = Path(__file__).resolve().parents[1] / ".github/workflows/stage-tagged-software.yml"


class DraftReceiptTests(unittest.TestCase):
    def test_draft_retains_the_real_builder_receipt_before_and_after_upload(self):
        # Run the identical trusted workflow snippet. No repository module runs in the write job.
        program = WORKFLOW.read_text().split(" <<'PY'\n", 1)[1].split("\n          PY\n", 1)[0]
        revision = "d" * 40
        proof = {"format": "xplat-independent-rebuild-v1", "source_revision": revision,
                 "workflow_run_id": "123", "builders": {"first": {"sha256sums_sha256": "1" * 64},
                                                       "second": {"sha256sums_sha256": "1" * 64}}}
        good = "```json\n" + json.dumps(proof, sort_keys=True, indent=2) + "\n```"
        fake = good.replace("123", "124")
        with TemporaryDirectory() as tmp:
            work = Path(tmp)
            assets = work / "assets"
            assets.mkdir()
            payload = sha256(b"artifact").hexdigest()
            (assets / "file").write_bytes(b"artifact")
            (assets / "SHA256SUMS").write_text(f"{payload}  file\n")
            builders = work / "builders.json"
            builders.write_text(json.dumps(proof))
            files = [{"name": p.name, "digest": "sha256:" + sha256(p.read_bytes()).hexdigest()} for p in assets.iterdir()]
            for phase, body, ok in (("stage", good, True), ("final", good, True), ("stage", "", False),
                                    ("final", fake, False), ("stage", good + "\n" + good, False),
                                    ("stage", good + "\n```json\n{}\n```", False)):
                with self.subTest(phase=phase, body=body[:30], ok=ok):
                    draft = work / "draft.json"
                    draft.write_text(json.dumps({"draft": True, "tag_name": "v4.1.0", "target_commitish": revision,
                                                 "body": body, "assets": files if phase == "final" else []}))
                    run = subprocess.run([sys.executable, "-", assets, draft, phase, "v4.1.0", revision, builders],
                                         input=dedent(program), text=True, capture_output=True)
                    self.assertEqual(run.returncode == 0, ok, run.stderr)
                    if not ok:
                        self.assertIn("builders.json", run.stderr)
