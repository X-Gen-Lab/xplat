#!/usr/bin/env python3
"""Replay the published v0.3 target matrix on the exact tagged sources."""
import argparse
from pathlib import Path
import sys
if not __package__:
    checkout = Path(__file__).resolve().parents[2]
    sys.path[:0] = [str(checkout), str(checkout / "host/src")]

from engineering.history.v03_release import historical

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--with-ch32", action="store_true")
    args = parser.parse_args()
    historical("v03_matrix.py", "v0.3.0", ["--out", args.out.resolve(), *(["--with-ch32"] if args.with_ch32 else [])],
               pass_revision=False)
