"""Compatibility entry point for xplat_engine.build."""

import sys
from pathlib import Path
if not __package__:
    checkout = Path(__file__).resolve().parents[2]
    sys.path[:0] = [str(checkout), str(checkout / "host/src")]

from xplat_engine.build import (
    read_json,
    input_path,
    stage_plan,
    engine_fingerprint as _engine_fingerprint,
    inventory,
    package,
    publish,
    read_frozen,
    check_budget,
    inspect_bundle,
    run,
    LOCK_FORMAT,
    IMAGE_FORMAT,
)


def engine_fingerprint(root=None):
    """Historical callers supplied the SDK root. The installed engine owns the code fingerprint."""
    return _engine_fingerprint()
