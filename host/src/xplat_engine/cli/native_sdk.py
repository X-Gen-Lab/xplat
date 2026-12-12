"""Install prepared native SDK environments and verify their offline identities."""
import argparse
from pathlib import Path

from xplat_engine.infrastructure.files import encoded
from xplat_engine.model.native_sdk import RELEASES
from xplat_engine.workspace.native_sdk import inspect, install, list_sdks


def main(argv):
    parser = argparse.ArgumentParser(prog="xplat sdk", description=__doc__,
                                     epilog="Set XPLAT_SDK_HOME to choose an isolated SDK registry.")
    actions = parser.add_subparsers(dest="action", required=True)
    actions.add_parser("list", help="check local registration records without executing SDK tools")
    add = actions.add_parser("install", help="install a verified local runtime, without downloading")
    add.add_argument("name", choices=sorted(RELEASES))
    add.add_argument("--from", dest="source", required=True, type=Path, help="prepared SDK runtime directory")
    add.add_argument("--in-place", action="store_true", help="pin the supplied directory without copying it")
    verify = actions.add_parser("inspect", help="recompute and verify installed SDK and toolchain identities")
    verify.add_argument("name", choices=sorted(RELEASES))
    args = parser.parse_args(argv)
    if args.action == "list":
        result = list_sdks()
    elif args.action == "install":
        result = install(args.name, args.source, args.in_place)
    else:
        result = inspect(args.name)
    print(encoded(result).decode(), end="")
    return 0
