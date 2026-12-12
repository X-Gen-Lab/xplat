"""Locate SDK data independently of the installed Host Engine code."""
import os
from pathlib import Path

from xplat_engine.infrastructure.files import shipped_root
from xplat_engine.model.manifest import ProjectError


def platform_root():
    selected = os.getenv("XPLAT_ROOT")
    root = Path(selected).expanduser().resolve() if selected else shipped_root()
    remedy = "unset XPLAT_ROOT, reinstall the wheel or select a matching platform bundle"
    if not (root / "platform/profiles/host.json").is_file() or not (root / "platform/targets").is_dir():
        raise ProjectError(f"invalid XPlat platform directory: {root}. Please {remedy}.")
    if selected:
        expected = shipped_root() / "VERSION"
        actual = root / "VERSION"
        # External development catalogs may be unversioned. A declared release
        # version must match the engine even when its selected inputs are identical.
        if expected.is_file() and actual.exists() and (
                not actual.is_file() or actual.read_bytes() != expected.read_bytes()):
            raise ProjectError(f"platform VERSION differs from the engine. Please {remedy}.")
    return root
