"""Reproducible, local-only scenarios for the three-node Host harness."""
import json
import tempfile

from .rollout import Rollout, RolloutError
from .simulator import Message, Operation


def command(sequence, value, major=1):
    return Message(major, Operation.SETPOINT, "remote", "gateway", sequence, value, 0)


def run_telemetry(fleet):
    request = command(1, 382)
    if fleet.exchange(request, damage=True):
        raise RuntimeError("corrupt frame reached the application")
    forward, = fleet.exchange(request)
    lost_reply, = fleet.exchange(forward)
    fleet.trace.append({"event": "dropped-reply", "source": lost_reply.source,
                        "sequence": lost_reply.sequence})
    # The retry carries the same sequence and value as the lost reply.
    fleet.route(request)
    if fleet.nodes["remote"].observed != (1, 382) or fleet.nodes["chassis"].applied != 1:
        raise RuntimeError("retried command did not converge exactly once")
    next_request = command(2, 271)
    fleet.exchange(next_request, cut_after=4)
    if fleet.exchange(next_request):
        raise RuntimeError("offline node emitted a reply")
    fleet.reconnect("gateway")
    fleet.route(next_request)
    if fleet.nodes["remote"].observed != (2, 271) or fleet.nodes["chassis"].applied != 2:
        raise RuntimeError("reconnect did not converge")
    return {"remote_status": list(fleet.nodes["remote"].observed),
            "chassis_applications": fleet.nodes["chassis"].applied}


def deliver_confirmation(fleet, rollout, message):
    """Only credit a receipt that traversed the management C frame receiver."""
    count = len(fleet.confirmations)
    fleet.exchange(message)
    if len(fleet.confirmations) != count + 1:
        raise RuntimeError("no complete confirmation frame at manager")
    receipt = fleet.confirmations[-1]
    credited = rollout.ack(receipt.transaction, receipt.source, receipt.value)
    fleet.trace.append({"event": "credited" if credited else "duplicate-confirmation",
                       "source": receipt.source, "transaction": receipt.transaction,
                       "confirmed": rollout.confirmed, "complete": rollout.complete})
    return credited


def offer(rollout, node, sequence):
    ticket = rollout.issue(node)
    return Message(1, Operation.INSTALL, "manager", node, sequence,
                   ticket["version"], ticket["transaction"])


def run_rollout(fleet):
    rollout = Rollout.start(transaction=41, installed={k: n.version for k, n in fleet.nodes.items()},
                            target_version=2)
    gateway_ack, = fleet.exchange(offer(rollout, "gateway", 1))
    if not deliver_confirmation(fleet, rollout, gateway_ack):
        raise RuntimeError("gateway did not confirm")
    # Upgraded gateway remains compatible with the legacy remote and chassis.
    fleet.route(command(3, 321, major=1))
    if fleet.nodes["remote"].observed != (3, 321):
        raise RuntimeError("legacy traffic failed in mixed fleet")
    fleet.route(command(4, 7, major=2))
    if fleet.nodes["chassis"].applied != 3:
        raise RuntimeError("unsupported wire version reached the chassis")

    chassis_request = offer(rollout, "chassis", 2)
    fleet.disconnect("chassis")
    if fleet.exchange(chassis_request) or rollout.complete:
        raise RuntimeError("offline chassis credited")
    # Resume the manager from a transferred JSON snapshot, with the request
    # issued but lacking a valid confirmation. Route through the same link.
    partial = rollout.snapshot()
    mixed_window = rollout.wire_window
    with tempfile.TemporaryFile(mode="w+", encoding="utf-8") as saved:
        json.dump(partial, saved)
        saved.seek(0)
        rollout = Rollout.restore(json.load(saved))
    fleet.trace.append({"event": "manager-restored", "snapshot": partial})
    fleet.reconnect("chassis")
    chassis_ack, = fleet.exchange(offer(rollout, "chassis", 2))
    if not deliver_confirmation(fleet, rollout, chassis_ack):
        raise RuntimeError("chassis did not confirm after restore")
    if deliver_confirmation(fleet, rollout, chassis_ack):
        raise RuntimeError("duplicate receipt counted twice")

    request = offer(rollout, "remote", 3)
    omitted, = fleet.exchange(request)
    fleet.trace.append({"event": "dropped-confirmation", "source": omitted.source,
                        "transaction": omitted.transaction})
    partial_complete = rollout.complete
    if partial_complete:
        raise RuntimeError("product completed with missing remote receipt")
    stale = Message(1, Operation.CONFIRM, "remote", "manager", 3, 2, 40)
    try:
        deliver_confirmation(fleet, rollout, stale)
    except RolloutError:
        fleet.trace.append({"event": "stale-confirmation-rejected", "transaction": 40})
    else:
        raise RuntimeError("accepted stale transaction")
    remote_ack, = fleet.exchange(offer(rollout, "remote", 3))
    if not deliver_confirmation(fleet, rollout, remote_ack) or not rollout.complete:
        raise RuntimeError("incomplete product")
    fleet.route(command(4, 7, major=2))
    if fleet.nodes["remote"].observed != (4, 7):
        raise RuntimeError("new wire major failed after all required confirmations")
    return {"transaction": 41, "order": ["gateway", "chassis", "remote"],
            "partial_complete": partial_complete, "complete": rollout.complete,
            "confirmed": rollout.confirmed, "mixed_wire_window": list(mixed_window),
            "final_wire_window": list(rollout.wire_window),
            "final_status": list(fleet.nodes["remote"].observed)}
