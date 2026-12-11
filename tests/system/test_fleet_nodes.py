"""End-to-end Host nodes communicate over the SDK C frame codec."""
import unittest

from tests.system.models.fleet.simulator import HostFleet, Message, Operation


class FleetNodeTests(unittest.TestCase):
    def setUp(self):
        self.fleet = HostFleet().__enter__()
        self.addCleanup(self.fleet.close)

    def test_fragmentation_crc_and_ack_loss(self):
        fleet = self.fleet
        request = Message(1, Operation.SETPOINT, "remote", "gateway", 1, 382, 0)
        self.assertEqual(fleet.exchange(request, damage=True), [])
        self.assertEqual(fleet.nodes["chassis"].applied, 0)
        # Keep the forward and the response before deliberately losing its ACK.
        forward, = fleet.exchange(request)
        response, = fleet.exchange(forward)
        self.assertEqual(fleet.nodes["chassis"].applied, 1)
        self.assertEqual(fleet.nodes["remote"].observed, None)
        second_forward, = fleet.exchange(request)
        second_reply, = fleet.exchange(second_forward)
        self.assertEqual(second_reply, response)
        fanout, = fleet.exchange(second_reply)
        self.assertEqual(fleet.exchange(fanout), [])
        self.assertEqual(fleet.nodes["remote"].observed, (1, 382))
        self.assertEqual(fleet.nodes["chassis"].applied, 1)
        self.assertTrue(any(r["event"] == "bad-frame" for r in fleet.trace))
        self.assertTrue(any(r["event"] == "duplicate" for r in fleet.trace))

    def test_disconnect_in_middle_and_reconnect(self):
        fleet = self.fleet
        plan = Message(1, Operation.SETPOINT, "remote", "gateway", 2, 111, 0)
        fleet.exchange(plan, cut_after=4)
        self.assertEqual(fleet.nodes["gateway"].online, False)
        self.assertEqual(fleet.exchange(plan), [])
        fleet.reconnect("gateway")
        fleet.route(plan)
        self.assertEqual(fleet.nodes["remote"].observed, (2, 111))

    def test_payload_shape_and_legacy_send_window(self):
        valid = Message(1, Operation.SETPOINT, "remote", "gateway", 7, 1, 0).encode()
        self.assertEqual(len(valid), 12)
        for bad in (valid[:-1], bytes([1, 255]) + valid[2:], valid[:3] + bytes([9]) + valid[4:]):
            with self.assertRaises(ValueError):
                Message.decode(bad)
        self.fleet.nodes["gateway"].version = 2
        self.fleet.nodes["chassis"].version = 2
        self.fleet.route(Message(2, Operation.SETPOINT, "remote", "gateway", 7, 1, 0))
        self.assertEqual(self.fleet.trace[-1]["event"], "unsupported-send-major")
        self.assertEqual(self.fleet.nodes["chassis"].applied, 0)

    def test_invalid_route_value_version_and_stale(self):
        fleet = self.fleet
        fleet.route(Message(1, Operation.SETPOINT, "remote", "chassis", 8, 1, 0))
        fleet.route(Message(1, Operation.SETPOINT, "remote", "gateway", 8, 1001, 0))
        fleet.route(Message(2, Operation.SETPOINT, "remote", "gateway", 8, 10, 0))
        self.assertEqual(fleet.nodes["chassis"].applied, 0)
        fleet.route(Message(1, Operation.SETPOINT, "remote", "gateway", 8, 10, 0))
        fleet.route(Message(1, Operation.SETPOINT, "remote", "gateway", 8, 100, 0))
        fleet.route(Message(1, Operation.SETPOINT, "remote", "gateway", 7, 0, 0))
        self.assertEqual(fleet.nodes["chassis"].applied, 1)
        self.assertEqual(fleet.nodes["remote"].observed, (8, 10))


if __name__ == "__main__":
    unittest.main()
