"""Replay the user-facing command with an isolated output directory."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[2]


class FleetDemoTest(unittest.TestCase):
    def test_replay_from_cli(self):
        with tempfile.TemporaryDirectory() as scratch:
            trace = Path(scratch) / "logs/wire.json"
            result = subprocess.run([sys.executable, "-m", "tests.system.models.fleet", "--trace", trace],
                                    cwd=ROOT, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            report = json.loads(trace.read_text())
            self.assertEqual(json.loads(result.stdout),
                             {k: v for k, v in report.items() if k != "trace"})
            self.assertEqual(report["environment"], "Linux Host instances")
            self.assertEqual(report["telemetry"]["remote_status"], [2, 271])
            self.assertTrue(report["rollout"]["complete"])
            self.assertFalse(report["rollout"]["partial_complete"])
            self.assertEqual(report["rollout"]["confirmed"], {"remote": 2, "chassis": 2, "gateway": 2})
            seen = {row["event"] for row in report["trace"]}
            self.assertTrue({"bad-frame", "reconnected", "duplicate", "confirmed-local",
                             "confirmation-arrived"} <= seen)
