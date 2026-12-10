#!/usr/bin/env python3
"""Reproduce the v0.3 software release using its frozen source and original assembler."""
import argparse
from pathlib import Path
import subprocess
import sys
import tempfile


def historical(script, revision, args, *, pass_revision=True):
    root = Path(__file__).resolve().parents[1]
    commit = subprocess.check_output(["git", "rev-parse", "--verify", "--end-of-options", revision + "^{commit}"],
                                     cwd=root, text=True).strip()
    # The frozen v0.3 tag owns its original checks, versions and six-asset inventory.
    subprocess.run(["git", "merge-base", "--is-ancestor", commit, "v0.3.0"], cwd=root, check=True)
    with tempfile.TemporaryDirectory(prefix="xplat-v03-replay-") as tmp:
        subprocess.run(["git", "clone", "--quiet", "--no-local", "--no-checkout", root, tmp], check=True)
        subprocess.run(["git", "checkout", "--quiet", "--detach", commit], cwd=tmp, check=True)
        flags = ["--revision", commit] if pass_revision else []
        subprocess.run([sys.executable, "tools/" + script, *flags, *args], cwd=tmp, check=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--revision", default="v0.3.0")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    historical("v03_release.py", args.revision, ["--out", args.out.resolve()])
