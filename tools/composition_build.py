"""Compatibility entry point for xplat_engine.build."""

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
