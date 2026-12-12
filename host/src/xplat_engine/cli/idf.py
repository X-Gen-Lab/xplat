"""Manage ESP-IDF components outside of the locked build."""
import argparse
from pathlib import Path

from xplat_engine.catalog.paths import platform_root
from xplat_engine.build.idf import export_components, prepare_components
from xplat_engine.model.native_sdk import RELEASES


def main(argv, root):
    parser = argparse.ArgumentParser(prog="xplat idf", description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    export = actions.add_parser("export", help="export selected libraries and their transitive dependencies")
    export.add_argument("--project", type=Path, required=True)
    export.add_argument("--module", action="append", required=True)
    prepare = actions.add_parser("prepare", help="resolve a trusted registry manifest online or restore a local cache")
    prepare.add_argument("--manifest", type=Path, required=True)
    prepare.add_argument("--target", required=True, help="ESP-IDF chip name")
    prepare.add_argument("--sdk", choices=sorted(name for name in RELEASES if name.startswith("esp-idf@")),
                         help="select the pinned SDK when several releases support this target")
    prepare.add_argument("--from-cache", type=Path,
                         help="restore and verify a local managed cache without running the online solver")
    for child in (export, prepare):
        child.add_argument("--out-dir", type=Path, required=True)
    args = parser.parse_args(argv)
    if args.action == "prepare":
        prepare_components(args.manifest, args.target, args.out_dir, sdk=args.sdk, cache=args.from_cache)
    else:
        export_components(args.project, root or platform_root(), args.module, args.out_dir)
    print(args.out_dir.resolve())
    return 0
