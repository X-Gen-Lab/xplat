"""Source-tree entry points used by the reference project templates."""
import sys
from pathlib import Path
if not __package__:
    checkout = Path(__file__).resolve().parents[2]
    sys.path[:0] = [str(checkout), str(checkout / "host/src")]

from xplat_engine.model.manifest import read_document
from xplat_engine.resolver import resolve

__all__ = ["read_document", "resolve"]
