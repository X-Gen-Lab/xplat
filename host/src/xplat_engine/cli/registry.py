"""Publish, lock or restore immutable offline component releases."""
import argparse
from pathlib import Path
import sys

from xplat_engine.catalog.registry import lock_request, publish_release, restore


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    publish_parser = actions.add_parser("publish", help="publish one immutable local release")
    publish_parser.add_argument("--recipe", type=Path, required=True)
    publish_parser.add_argument("--source-dir", type=Path, help="source root (default: recipe directory)")
    lock_parser = actions.add_parser("lock", help="resolve a request and check its full cache")
    lock_parser.add_argument("--request", type=Path, required=True)
    lock_parser.add_argument("--lock", type=Path, required=True)
    restore_parser = actions.add_parser("restore", help="restore using only the lock and immutable cache")
    restore_parser.add_argument("--lock", type=Path, required=True)
    restore_parser.add_argument("--dest", type=Path, required=True)
    for sub in (publish_parser, lock_parser, restore_parser):
        sub.add_argument("--registry", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        if args.action == "publish":
            result = publish_release(args.registry, args.recipe, args.source_dir)
        elif args.action == "lock":
            result = lock_request(args.registry, args.request, args.lock)
        else:
            result = restore(args.registry, args.lock, args.dest)
    except (OSError, ValueError) as exc:
        print(f"registry {args.action}: {exc}", file=sys.stderr)
        return 1
    print(f"{args.action} OK, snapshot SHA-256 {result}")
    return 0
