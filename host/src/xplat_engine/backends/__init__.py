"""BuildBackend consumes a frozen IR and a freshly staged, hash-verified input tree."""
from pathlib import Path
from typing import Protocol


class BuildBackend(Protocol):
    def probe(self, plan: dict, env: dict[str, str]) -> tuple[dict, dict]:
        """Return (local tools, portable toolchain fingerprint)."""

    def prepare(self, plan: dict, stage: Path, tools: dict, env: dict[str, str]) -> tuple[object, dict]:
        """Return (private build inputs, portable compiler dependency fingerprints)."""

    def build(self, plan: dict, stage: Path, prepared: object, tools: dict, env: dict[str, str]) -> Path:
        """Write the selected deliverables as regular files under stage/image."""

    def inspect(self, plan: dict, image: Path, tools: dict, env: dict[str, str]) -> dict:
        """Return measured resource usage for the completed image."""
