"""Parse and dispatch project, target and toolchain workspace commands."""
import argparse
from pathlib import Path
import subprocess
import sys

from xplat_engine.workspace import COMPOSITION_TEMPLATES, doctor, init_project, show_catalog


def main(argv):
    parser = argparse.ArgumentParser(prog="xplat")
    commands = parser.add_subparsers(dest="command", required=True)
    init = commands.add_parser("init", help="create an external project")
    init.add_argument("directory", nargs="?", type=Path, default=Path("."))
    init.add_argument("--name")
    init.add_argument("--template", choices=(*COMPOSITION_TEMPLATES, "robot"), default="component",
                      help="project template (default: component)")
    check = commands.add_parser("doctor", help="check build tools in the current environment")
    check.add_argument("--target", help="override the project target (default without a project: host)")
    check.add_argument("--project", type=Path)
    for key in ("board", "target"):
        show = commands.add_parser(key)
        show.add_argument("action", choices=("list",))
        show.add_argument("--project", type=Path, help="include project-supplied target manifests")
    args = parser.parse_args(argv)
    try:
        if args.command == "doctor":
            return doctor(args.target, args.project)
        if args.command == "init":
            init_project(args.directory, args.name, args.template)
        else:
            show_catalog(args.command, args.project)
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 1
    return 0
