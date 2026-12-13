"""Regression tests of the shared receipt and Git evidence boundaries."""
from pathlib import PurePosixPath
from types import SimpleNamespace
import unittest

from engineering.quality.tree_metrics import summarize
from xplat_engine.verification.receipts import execution_identity, validate_report


class SoftwareRecovery(unittest.TestCase):
    def test_inventory_refuses_wrong_path_count_or_repeated_blob_name(self):
        tree = SimpleNamespace(files={"left", "right"})
        row = PurePosixPath("left"), "100644", b"equal bytes"
        for records in ([row], [row, row], []):
            with self.assertRaisesRegex(ValueError, "Git path"):
                summarize(tree, records)

    def test_qualification_depends_on_inputs_artifacts_and_observer(self):
        original = execution_identity({"board": "a"}, {"app.elf": "a"}, {"id": "a"})
        for plan, files, tool in [("b", "a", "a"), ("a", "b", "a"), ("a", "a", "b")]:
            self.assertNotEqual(original, execution_identity({"board": plan}, {"app.elf": files}, {"id": tool}))
        self.assertEqual(original, execution_identity({"board": "a"}, {"app.elf": "a", "test-result.json": "b"},
                                                       {"id": "a"}))

    def test_success_marker_cannot_override_unfinished_or_failed_execution(self):
        test = {"executor": "renode-cortex", "probes": {"result": [32, 42]}}
        plan = {"test": test, "board": "b", "build": {"layout": {"origin": 512}}}
        outcome = {"state": "returned", "exit_code": 0, "progress": [], "window_ms": 41}
        valid = {"level": "model", "passed": True, "model": "renode-b", "symbols": {"result": 42},
                 "vector_base": 512, "exit_code": 0, "application": outcome}

        def verify(report):
            validate_report(report, plan=plan, require_status=True)

        verify(valid)
        for change in [{"timed_out": True}, {"aborted": True}, {"exit_code": 23}, {"symbols": {}},
                       {"application": None}, {"application": outcome | {"exit_code": False}},
                       {"application": outcome | {"exit_code": 23}}, {"application": outcome | {"state": "fault"}},
                       {"application": outcome | {"state": "unstarted"}}]:
            with self.subTest(change=change), self.assertRaises(ValueError):
                verify(valid | change)
        with self.assertRaises(ValueError):
            verify({k: v for k, v in valid.items() if k != "application"})
        test.update(completion="running", progress="cycles")
        live = outcome | {"state": "running", "exit_code": None}
        for pair in ([1, 2], [2**32 - 1, 0]):
            verify(valid | {"application": live | {"progress": pair}})
        for pair in ([], [1], [3, 3], [4, 0], [0, 2**31]):
            with self.assertRaises(ValueError):
                verify(valid | {"application": live | {"progress": pair}})
