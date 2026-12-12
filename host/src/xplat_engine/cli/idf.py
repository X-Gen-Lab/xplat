"""Manage ESP-IDF components outside of the locked build."""
import argparse
from pathlib import Path

from xplat_engine.catalog.paths import platform_root
from xplat_engine.build.idf import export_components, prepare_components


def main(argv, root):
    parser = argparse.ArgumentParser(prog="xplat idf", description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    export = actions.add_parser("export", help="export selected libraries and their transitive dependencies")
    export.add_argument("--project", type=Path, required=True)
    export.add_argument("--module", action="append", required=True)
    prepare = actions.add_parser("prepare", help="resolve a trusted registry manifest online in the active IDF SDK")
    prepare.add_argument("--manifest", type=Path, required=True)
    prepare.add_argument("--target", required=True, help="ESP-IDF chip name")
    for child in (export, prepare):
        child.add_argument("--out-dir", type=Path, required=True)
    args = parser.parse_args(argv)
    if args.action == "prepare":
        prepare_components(args.manifest, args.target, args.out_dir)
    else:
        export_components(args.project, root or platform_root(), args.module, args.out_dir)
    print(args.out_dir.resolve())
    return 0
