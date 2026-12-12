"""Locate SDK data independently of the installed Host Engine code."""
import os
from pathlib import Path

from xplat_engine.infrastructure.files import shipped_root
from xplat_engine.model.manifest import ProjectError


def platform_root():
    selected = os.getenv("XPLAT_ROOT")
    root = Path(selected).expanduser().resolve() if selected else shipped_root()
    if not (root / "platform/profiles/host.json").is_file() or not (root / "platform/targets").is_dir():
        raise ProjectError(f"invalid XPlat platform directory: {root}")
    return root
