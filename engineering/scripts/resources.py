"""Compatibility entry point for xplat_engine.reference_resources."""
from pathlib import Path
import sys

if not __package__:

    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

if not __package__:
    checkout = Path(__file__).resolve().parents[2]
    sys.path[:0] = [str(checkout), str(checkout / "host/src")]

from xplat_engine.reference_resources import (
    default_catalog,
    require,
    _read,
    read_document,
    read_catalog,
    fields,
    identifier,
    indexed_catalog,
    resolve,
    main,
)


ROOT = Path(__file__).resolve().parents[2]
CATALOG = ROOT / "platform/hardware/reference-boards.json"
EXAMPLE = ROOT / "examples/board-resources.json"


if __name__ == "__main__":
    raise SystemExit(main())
