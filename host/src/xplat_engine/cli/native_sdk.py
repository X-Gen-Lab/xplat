"""Install pinned source SDKs or prepared native runtimes and verify their identities."""
import argparse
import os
from pathlib import Path

from xplat_engine.catalog.paths import platform_root
from xplat_engine.model.sdk_manifest import CATALOG
from xplat_engine.infrastructure.files import encoded
from xplat_engine.workspace.native_sdk import inspect, install, list_sdks


def main(argv):
    parser = argparse.ArgumentParser(prog="xplat sdk", description=__doc__,
                                     epilog="Set XPLAT_SDK_HOME to choose an isolated SDK registry.")
    actions = parser.add_subparsers(dest="action", required=True)
    actions.add_parser("list", help="check local registration records without executing SDK tools")
    add = actions.add_parser("install", help="install pinned sources or a local runtime")
    add.add_argument("name", help="exact SDK ID@version from sdk list")
    add.add_argument("--cache", type=Path, help="directory of SHA-256-addressed source archives")
    add.add_argument("--offline", action="store_true", help="require cached archives without downloading")
    add.add_argument("--repair", action="store_true", help="replace source registration and refresh damaged archives")
    add.add_argument("--from", dest="source", type=Path, help="prepared SDK runtime directory")
    add.add_argument("--in-place", action="store_true", help="pin the supplied directory without copying it")
    verify = actions.add_parser("verify", aliases=["inspect"], help="verify installed SDK and toolchain identities")
    verify.add_argument("name", help="exact SDK ID@version")
    args = parser.parse_args(argv)
    if args.action != "list" or (os.getenv("XPLAT_ROOT") and
                                 (Path(os.environ["XPLAT_ROOT"]).expanduser() / CATALOG).is_file()):
        platform_root()
    if args.action == "list":
        result = list_sdks()
    elif args.action == "install":
        result = install(args.name, args.source, args.in_place,
                         cache=args.cache, offline=args.offline, repair=args.repair)
    else:
        result = inspect(args.name)
    print(encoded(result).decode(), end="")
    return 0
