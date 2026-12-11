"""Compatibility entry point for xplat_engine.workspace."""

import sys
from pathlib import Path
if not __package__:
    checkout = Path(__file__).resolve().parents[2]
    sys.path[:0] = [str(checkout), str(checkout / "host/src")]

from xplat_engine.workspace import (
    COMPOSITION_TEMPLATES,
    doctor,
    init_component,
    init_project,
    show_catalog,
    target_rows,
)
from xplat_engine.cli.workspace import main
