#!/usr/bin/env python3
"""Replay the published v0.3 coverage measurement on the exact tagged sources."""
import argparse
from pathlib import Path
import sys
if not __package__:
    checkout = Path(__file__).resolve().parents[2]
    sys.path[:0] = [str(checkout), str(checkout / "host/src")]

from engineering.history.v03_release import historical

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    flags = ["--output", args.output.resolve()] if args.output else []
    historical("v03_coverage.py", "v0.3.0", flags, pass_revision=False)
