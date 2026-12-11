#!/usr/bin/env python3
"""Verify historical v0.3 assets against their original SBOM generator."""
import argparse
from pathlib import Path
import sys
if not __package__:
    checkout = Path(__file__).resolve().parents[2]
    sys.path[:0] = [str(checkout), str(checkout / "host/src")]

from engineering.history.v03_release import historical

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--revision", default="v0.3.0")
    parser.add_argument("--assets", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    historical("v03_sbom.py", args.revision, ["--assets", args.assets.resolve(), "--output", args.output.resolve()])
