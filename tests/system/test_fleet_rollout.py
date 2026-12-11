"""Contract of the Host coordinator, including its restart boundary."""
import copy
import json
import unittest

from tests.system.models.fleet.rollout import Rollout, RolloutError


BASE = {"remote": 1, "chassis": 1, "gateway": 1}


class RolloutTests(unittest.TestCase):
    def test_partial_restarts_and_final_confirmation(self):
        rollout = Rollout.start(432, BASE, 2)
        for count, node in enumerate(("gateway", "chassis", "remote")):
            self.assertFalse(rollout.complete)
            self.assertEqual(rollout.next_node, node)
            self.assertEqual(len(rollout.confirmed), count)
            self.assertEqual(rollout.wire_window, (1, 1))
            request = rollout.issue(node)
            self.assertEqual(request, {"transaction": 432, "node": node, "version": 2})
            # Offline: no acknowledgement. A restart resends the exact request.
            rollout = Rollout.restore(json.loads(json.dumps(rollout.snapshot())))
            self.assertEqual(request, rollout.issue(node))
            self.assertTrue(rollout.ack(432, node, 2))
            rollout = Rollout.restore(rollout.snapshot())
            self.assertFalse(rollout.ack(432, node, 2))
        self.assertTrue(rollout.complete)
        self.assertIsNone(rollout.next_node)
        self.assertEqual(rollout.wire_window, (1, 2))
        self.assertEqual(rollout.confirmed, dict.fromkeys(BASE, 2))
        with self.assertRaises(RolloutError):
            rollout.issue("remote")

    def test_rejects_stale_future_wrong_or_unsolicited_ack_without_progress(self):
        rollout = Rollout.start(42, BASE, 2)
        with self.assertRaises(RolloutError):
            rollout.ack(42, "gateway", 2)
        rollout.issue("gateway")
        previous = rollout.snapshot()
        for args in [(41, "gateway", 2), (43, "gateway", 2), (42, "gateway", 1),
                     (42, "remote", 2), (42, "manager", 2), (42.0, "gateway", 2)]:
            with self.subTest(args=args), self.assertRaises(RolloutError):
                rollout.ack(*args)
        with self.assertRaises(RolloutError):
            rollout.issue("remote")
        self.assertEqual(rollout.snapshot(), previous)

    def test_required_roles_versions_and_transaction_range(self):
        for txn, installed, target in [(1, BASE, 3), (1, BASE, False),
                                       (1, {**BASE, "gateway": 2}, 1),
                                       (1, {"gateway": 1}, 2), (1, {**BASE, "other": 1}, 2),
                                       (0, BASE, 2), (True, BASE, 2), (2**32, BASE, 2),
                                       (1, {**BASE, "chassis": True}, 2)]:
            with self.subTest(txn=txn, installed=installed, target=target):
                with self.assertRaises(RolloutError):
                    Rollout.start(txn, installed, target)
        same = Rollout.start(2**32 - 1, {**BASE, "gateway": 2}, 2)
        self.assertEqual(same.next_node, "gateway")
        self.assertFalse(same.complete)

    def test_rejects_corrupt_reordered_or_inconsistent_snapshot(self):
        original = Rollout.start(5, BASE, 2).snapshot()
        for change in [{"schema": True}, {"extra": 0}, {"confirmed": ["remote"]},
                       {"confirmed": ["gateway", "gateway"]}, {"issued": "remote"},
                       {"confirmed": "gateway"}, {"transaction": -1}]:
            altered = copy.deepcopy(original)
            altered.update(change)
            with self.subTest(change=change), self.assertRaises(RolloutError):
                Rollout.restore(altered)
        self.assertEqual(Rollout.restore(original).snapshot(), original)

    def test_snapshot_and_inputs_are_detached(self):
        before = dict(BASE)
        rollout = Rollout.start(7, before, 2)
        before["remote"] = 2
        snapshot = rollout.snapshot()
        snapshot["initial"]["remote"] = 2
        snapshot["confirmed"].append("gateway")
        self.assertEqual(rollout.snapshot()["initial"], BASE)
        self.assertEqual(rollout.confirmed, {})
