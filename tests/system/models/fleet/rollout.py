"""Serializable Host transaction for a three-role product version change.

Persist snapshot() after issuing and before sending an INSTALL, and after
accepting a CONFIRM. The transport calls ack only for a decoded confirmation.
The manager supplies a unique transaction number per rollout.
"""
ORDER = ("gateway", "chassis", "remote")
WIRE_WINDOWS = {1: (1, 1), 2: (1, 2)}


class RolloutError(ValueError):
    """The request or snapshot cannot advance this product transaction."""


def known_version(value):
    return type(value) is int and value in WIRE_WINDOWS


def common_window(versions):
    windows = [WIRE_WINDOWS[v] for v in versions]
    floor = max(window[0] for window in windows)
    ceiling = min(window[1] for window in windows)
    if floor > ceiling:
        raise RolloutError("mixed product versions have no common wire major")
    return floor, ceiling


class Rollout:
    def __init__(self, transaction, installed, target_version):
        if type(transaction) is not int or not 0 < transaction <= 0xffffffff:
            raise RolloutError("transaction must be a positive uint32")
        if not isinstance(installed, dict) or set(installed) != set(ORDER):
            raise RolloutError("installed requires gateway, chassis and remote")
        if not known_version(target_version) or not all(known_version(v) for v in installed.values()):
            raise RolloutError("unrecognized software version")
        if any(v > target_version for v in installed.values()):
            raise RolloutError("downgrade not permitted")
        # Verify that every intermediate deployment can continue communicating.
        candidate = installed.copy()
        common_window(candidate.values())
        for node in ORDER:
            candidate[node] = target_version
            common_window(candidate.values())
        self.transaction = transaction
        self.target_version = target_version
        self._initial = installed.copy()
        self._confirmed = {}
        self._issued = None

    @classmethod
    def start(cls, transaction, installed, target_version):
        return cls(transaction, installed, target_version)

    @property
    def complete(self):
        return len(self._confirmed) == len(ORDER)

    @property
    def next_node(self):
        return None if self.complete else ORDER[len(self._confirmed)]

    @property
    def confirmed(self):
        return self._confirmed.copy()

    @property
    def wire_window(self):
        return common_window((self._initial | self._confirmed).values())

    def issue(self, node):
        """Return a repeatable INSTALL identity; no version is confirmed here."""
        if self.complete or node != self.next_node:
            raise RolloutError(f"expected next node {self.next_node!r}, got {node!r}")
        self._issued = node
        return {"transaction": self.transaction, "node": node, "version": self.target_version}

    def ack(self, transaction, node, version):
        """Commit one matching confirmed version; matching duplicate returns False."""
        if type(transaction) is not int or transaction != self.transaction:
            raise RolloutError("confirmation belongs to another transaction")
        if not known_version(version) or version != self.target_version:
            raise RolloutError("confirmation carries wrong target version")
        if node not in ORDER:
            raise RolloutError("unknown confirmation role")
        if node in self._confirmed:
            return False
        if self._issued != node:
            raise RolloutError("confirmation does not match an issued request")
        self._confirmed[node] = version
        self._issued = None
        return True

    def snapshot(self):
        return {"schema": 1, "transaction": self.transaction,
                "initial": self._initial.copy(), "target_version": self.target_version,
                "confirmed": list(self._confirmed), "issued": self._issued}

    @classmethod
    def restore(cls, snapshot):
        """Reconstruct only a state reachable through ordered issue/confirmation."""
        keys = {"schema", "transaction", "initial", "target_version", "confirmed", "issued"}
        if not isinstance(snapshot, dict) or set(snapshot) != keys:
            raise RolloutError("invalid snapshot fields")
        if type(snapshot["schema"]) is not int or snapshot["schema"] != 1:
            raise RolloutError("unsupported snapshot version")
        rollout = cls.start(snapshot["transaction"], snapshot["initial"], snapshot["target_version"])
        confirmed = snapshot["confirmed"]
        if not isinstance(confirmed, list) or confirmed != list(ORDER[:len(confirmed)]):
            raise RolloutError("confirmed roles must form an ordered dependency prefix")
        for node in confirmed:
            rollout.issue(node)
            rollout.ack(rollout.transaction, node, rollout.target_version)
        if snapshot["issued"] is not None:
            rollout.issue(snapshot["issued"])
        return rollout
