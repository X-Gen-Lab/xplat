#!/usr/bin/env python3
"""Replay v0.4 reference behavior from the reviewed recovery source tree."""
import argparse
import os
from pathlib import Path
import subprocess
import sys
import tempfile


RECOVERY = "0ec6385cc63e63ac491b93bfad8d736032773e41"
ROOT = Path(__file__).resolve().parents[2]
REGRESSIONS = (
    "tests.test_catalog",
    "tests.test_cli",
    "tests.test_locked_targets",
    "tests.test_factory",
    "tests.test_factory_report",
    "tests.test_product",
    "tests.test_resources",
    "tests.test_host_boundaries.HostBoundaryTests.test_schema_one_replay_accepts_existing_json_filenames",
)


def run(*, target_evidence=None, artifacts=None, runtime=False):
    tool_env = {name: value for name, value in os.environ.items() if name not in {"PYTHONPATH", "XPLAT_ROOT"}}
    tool_env["PYTHONDONTWRITEBYTECODE"] = "1"
    with tempfile.TemporaryDirectory(prefix="xplat-recovery-") as temp:
        checkout = Path(temp) / "checkout"
        # Hosted checkouts and temporary directories can be on different mounts.
        subprocess.run(["git", "clone", "-q", "--no-local", "--no-checkout", ROOT, checkout],
                       check=True, env=tool_env)
        subprocess.run(["git", "checkout", "-q", "--detach", RECOVERY],
                       cwd=checkout, check=True, env=tool_env)
        if target_evidence is not None:
            flags = ["--runtime"] if runtime else []
            subprocess.run([sys.executable, "tools/replay_targets.py", "--evidence", target_evidence,
                            "--assets", artifacts, *flags], cwd=checkout, check=True, env=tool_env)
            return
        subprocess.run([sys.executable, "-m", "unittest", "-v", *REGRESSIONS],
                       cwd=checkout, check=True, env=tool_env)
        archive = Path(temp) / "robot-three-node.zip"
        subprocess.run([sys.executable, "tools/product.py", "--manifest", "examples/product-three-node.json",
                        "--out", archive], cwd=checkout, check=True, env=tool_env)
        if archive.read_bytes() != (checkout / "evidence/product/robot-three-node.zip").read_bytes():
            raise ValueError("historical product differs from the original reference archive")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest="mode", required=True)
    modes.add_parser("regressions", help="run the frozen schema 1, factory model and product regressions")
    targets = modes.add_parser("targets", help="rebuild the legacy target/variant engineering locks")
    targets.add_argument("--evidence", type=Path, required=True)
    targets.add_argument("--assets", type=Path, required=True)
    targets.add_argument("--runtime", action="store_true")
    args = parser.parse_args()
    try:
        if args.mode == "regressions":
            run()
        else:
            run(target_evidence=args.evidence.resolve(), artifacts=args.assets.resolve(), runtime=args.runtime)
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        parser.exit(1, f"Historical recovery failed: {error}\n")


if __name__ == "__main__":
    main()
