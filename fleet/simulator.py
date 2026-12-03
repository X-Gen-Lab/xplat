"""Deterministic Host model of a remote, a gateway and a simulated chassis."""
from contextlib import ExitStack
from dataclasses import dataclass
from enum import IntEnum
from pathlib import Path
import struct
import tempfile

from .wire import NativeWire


class Operation(IntEnum):
    SETPOINT = 1
    STATUS = 2
    INSTALL = 3
    CONFIRM = 4


ROLES = ("manager", "remote", "gateway", "chassis")
HEADER = struct.Struct(">BBBBHHI")


@dataclass(frozen=True)
class Message:
    major: int
    op: Operation
    source: str
    target: str
    sequence: int
    value: int
    transaction: int

    def encode(self):
        return HEADER.pack(self.major, self.op, ROLES.index(self.source),
                           ROLES.index(self.target), self.sequence, self.value, self.transaction)

    @classmethod
    def decode(cls, payload):
        if len(payload) != HEADER.size:
            raise ValueError("invalid fleet payload length")
        major, op, source, target, sequence, value, transaction = HEADER.unpack(payload)
        if source >= len(ROLES) or target >= len(ROLES):
            raise ValueError("unknown fleet address")
        return cls(major, Operation(op), ROLES[source], ROLES[target], sequence, value, transaction)

    def relay(self, source, target, op):
        return Message(self.major, op, source, target, self.sequence, self.value, self.transaction)


class Node:
    def __init__(self, role):
        self.role = role
        self.version = 1
        self.online = True
        self.applied = 0
        self.observed = None
        self.install = None

    def receive(self, msg):
        if not 1 <= msg.major <= self.version:
            return "unsupported-major", []
        if msg.op == Operation.INSTALL:
            if (msg.major != 1 or msg.source != "manager" or msg.transaction == 0
                    or msg.value not in (1, 2) or msg.value < self.version):
                return "invalid-install", []
            stamp = msg.transaction, msg.value
            if self.install and (stamp[0] < self.install[0]
                                 or (stamp[0] == self.install[0] and stamp != self.install)):
                return "stale-install", []
            self.install = stamp
            self.version = msg.value
            return "confirmed-local", [msg.relay(self.role, "manager", Operation.CONFIRM)]
        if msg.transaction or msg.value > 1000 or msg.sequence == 0:
            return "invalid-business-message", []
        if self.role == "gateway":
            if msg.op == Operation.SETPOINT and msg.source == "remote":
                return "relay", [msg.relay("gateway", "chassis", msg.op)]
            if msg.op == Operation.STATUS and msg.source == "chassis":
                return "relay", [msg.relay("gateway", "remote", msg.op)]
        if self.role == "chassis" and msg.op == Operation.SETPOINT and msg.source == "gateway":
            response = msg.relay("chassis", "gateway", Operation.STATUS)
            if self.observed and msg.sequence <= self.observed[0]:
                if (msg.sequence, msg.value) == self.observed:
                    return "duplicate", [response]
                return "stale-or-conflicting", []
            self.applied += 1
            self.observed = msg.sequence, msg.value
            return "applied-to-model", [response]
        if self.role == "remote" and msg.op == Operation.STATUS and msg.source == "gateway":
            if self.observed and msg.sequence <= self.observed[0]:
                return "stale-status", []
            self.observed = msg.sequence, msg.value
            return "telemetry", []
        return "wrong-route", []


class HostFleet:
    """Own independent C decoders for three nodes and a management test port."""
    def __init__(self):
        self.stack = ExitStack()
        self.trace = []
        self.nodes = {role: Node(role) for role in ROLES if role != "manager"}
        self.confirmations = []

    def __enter__(self):
        try:
            folder = Path(self.stack.enter_context(tempfile.TemporaryDirectory()))
            self.wire = NativeWire(folder)
            self.receivers = {}
            for role in ROLES:
                receiver = self.wire.new_receiver()
                self.stack.callback(self.wire.lib.fleet_receiver_free, receiver)
                self.receivers[role] = receiver
            return self
        except BaseException:
            self.close()
            raise

    def close(self):
        self.stack.close()

    def __exit__(self, *error):
        self.close()

    def disconnect(self, role):
        self.nodes[role].online = False
        self.wire.lib.fleet_receiver_reset(self.receivers[role])
        self.trace.append({"event": "disconnected", "node": role})

    def reconnect(self, role):
        self.nodes[role].online = True
        self.trace.append({"event": "reconnected", "node": role})

    def exchange(self, message, *, damage=False, cut_after=None):
        data = self.wire.encode(message.encode())
        if damage:
            # Change an unescaped address octet (index 4 is the source ID);
            # the length and final CRC of the original frame stay on the wire.
            data = data[:4] + bytes([data[4] ^ 1]) + data[5:]
        target = message.target
        if any(role != "manager" and not self.nodes[role].online
               for role in (message.source, target)):
            self.trace.append({"event": "offline-drop", "source": message.source, "node": target})
            return []
        if message.source != "manager" and not 1 <= message.major <= self.nodes[message.source].version:
            self.trace.append({"event": "unsupported-send-major", "node": message.source,
                               "major": message.major})
            return []
        if cut_after is not None:
            if target == "manager" or not 0 < cut_after < len(data):
                raise ValueError("cut must interrupt a frame destined for a node")
            data = data[:cut_after]
        replies = []
        chunks = [data[:1], data[1:4], data[4:]]
        self.trace.append({"event": "wire", "source": message.source, "node": target,
                           "hex": data.hex(), "fragments": [len(c) for c in chunks if c]})
        for chunk in chunks:
            for payload in self.wire.feed(self.receivers[target], chunk):
                if payload is None:
                    self.trace.append({"event": "bad-frame", "node": target})
                    continue
                try:
                    decoded = Message.decode(payload)
                except ValueError:
                    self.trace.append({"event": "bad-payload", "node": target})
                    continue
                if decoded.target != target or decoded.source != message.source:
                    self.trace.append({"event": "address-mismatch", "node": target})
                    continue
                if target == "manager":
                    if decoded.op == Operation.CONFIRM and decoded.major == 1:
                        self.confirmations.append(decoded)
                        self.trace.append({"event": "confirmation-arrived", "source": decoded.source,
                                           "transaction": decoded.transaction, "version": decoded.value})
                else:
                    event, output = self.nodes[target].receive(decoded)
                    self.trace.append({"event": event, "node": target, "sequence": decoded.sequence})
                    replies.extend(output)
        if cut_after is not None:
            self.disconnect(target)
        return replies

    def route(self, message):
        queue = [message]
        while queue:
            queue = [reply for current in queue for reply in self.exchange(current)]
