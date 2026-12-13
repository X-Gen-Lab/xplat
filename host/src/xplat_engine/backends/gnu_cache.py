"""Output-local GNU object reuse. Never share entries between build directories."""
from xplat_engine.infrastructure.files import encoded, file_hash, publish, require, sha


class ObjectCache:
    """Keep only compiled units. All input discovery, link and execution run again."""

    def __init__(self, plan, stage, decisions, identity):
        self.root = stage.parent / ".gnu-objects"
        self.root.mkdir(exist_ok=True)
        require(self.root.is_dir() and not self.root.is_symlink(), "GNU cache must be a local directory")
        self.scope = sha(encoded({
            "schema": 1, "engine_and_tools": identity, "abi": plan["abi"],
            "sdk": plan["build"]["source_sdk"]["identity"]["sha256"],
            "support": {k: file_hash(stage / k) for k in plan["build"]["files"].values()},
            "options": decisions["decisions/gnu-options"], "macros": decisions["decisions/gnu-macros"],
        }))
        self.decisions = decisions
        self.entries = {}

    def restore(self, source, destination):
        key = sha(encoded([self.scope, source, self.decisions["translation/" + source],
                           self.decisions["driver/" + source]]))
        entry = self.entries[source] = {"key": key, "hit": False}
        path = self.root / key
        require(not path.is_symlink(), "GNU object cache entry must not be a symlink")
        if not path.exists():
            return False
        require(path.is_file(), "GNU cache entry is not a file")
        data = path.read_bytes()
        payload = data[64:]
        if payload and sha(key.encode() + payload).encode() == data[:64]:
            destination.write_bytes(payload)
            entry.update(hit=True, sha256=sha(payload))
            return True
        entry["discarded"] = "digest mismatch"
        return False

    def remember(self, source, obj):
        entry = self.entries[source]
        payload = obj.read_bytes()
        key = entry["key"]
        entry["sha256"] = sha(payload)
        publish(self.root / key, sha(key.encode() + payload).encode() + payload)

    def check(self, objects, stage):
        for path, source in objects.items():
            require(file_hash(stage / path) == self.entries[source]["sha256"],
                    f"compiled object changed: {source}")
        publish(self.root / "last.json", encoded(self.entries))
