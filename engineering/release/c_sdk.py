#!/usr/bin/env python3
"""Build the standalone C SDK source archive for an exact Git revision."""
import argparse
import os
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
if not __package__:
    sys.path[:0] = [str(ROOT), str(ROOT / "host/src")]

from engineering.release.release_layout import Source, build_sdk, sdk_sources


def write_archive(destination, data):
    with tempfile.NamedTemporaryFile(dir=destination.parent, prefix=".xplat-sdk-", delete=False) as pending:
        temporary = Path(pending.name)
        try:
            pending.write(data)
            pending.flush()
            os.fsync(pending.fileno())
            pending.close()
            os.link(temporary, destination)
        finally:
            temporary.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--revision", default="HEAD")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    try:
        source = Source(args.revision)
        sdk = source.layout.sdk.removesuffix(".tar.gz")
        data = build_sdk(source.blob, sdk_sources(source.blob), sdk, source.epoch)
        write_archive(args.output, data)
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        print(f"C SDK assembly failed {error}", file=sys.stderr)
        return 1
    print(args.output)
    return 0


if __name__ == "__main__":
    sys.exit(main())
