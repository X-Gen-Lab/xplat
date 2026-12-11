"""Compatibility entry point for xplat_engine.registry."""
if not __package__:
    from pathlib import Path
    import sys

    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import sys
from pathlib import Path
if not __package__:
    checkout = Path(__file__).resolve().parents[2]
    sys.path[:0] = [str(checkout), str(checkout / "host/src")]

from xplat_engine.cli.registry import main
from xplat_engine.catalog.registry import (
    catalog_id,
    schema,
    read_json,
    relpath,
    bounded_file,
    validate_paths,
    dependency_map,
    validate_manifest,
    validate_record,
    check_digest,
    check_index,
    immutable,
    publish_release,
    version_tuple,
    matches,
    check_cycles,
    resolve,
    load_snapshot,
    materialize,
    lock_request,
    restore,
)


if __name__ == "__main__":
    raise SystemExit(main())
