"""Compatibility entry point for xplat_engine.build."""

import sys
from pathlib import Path
if not __package__:
    checkout = Path(__file__).resolve().parents[2]
    sys.path[:0] = [str(checkout), str(checkout / "host/src")]

from xplat_engine.model.build import read_json, input_path, check_budget, LOCK_FORMAT, IMAGE_FORMAT
from xplat_engine.build.frozen import stage_plan, engine_fingerprint as _engine_fingerprint, read_frozen
from xplat_engine.infrastructure.files import inventory
from xplat_engine.build.artifacts import package, publish
from xplat_engine.verification.images import inspect_bundle
from xplat_engine.build import run


def engine_fingerprint(root=None):
    """Historical callers supplied the SDK root. The installed engine owns the code fingerprint."""
    return _engine_fingerprint()
