"""Run unittest discovery and verify that every selected tracked test module loaded."""
import argparse
from fnmatch import fnmatchcase
import os
from pathlib import Path, PurePosixPath
import sys
import unittest


def arguments():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("-s", "--start-directory", required=True, type=PurePosixPath)
    parser.add_argument("-t", "--top-level-directory", type=PurePosixPath)
    parser.add_argument("-p", "--pattern", default="test*.py")
    parser.add_argument("-v", "--verbose", action="store_true")
    return parser


def tracked_tests(tracked):
    return {path for path in tracked if path.is_relative_to("tests") and path.match("test_*.py")}


def selected_tests(tracked, selection):
    start = selection.start_directory
    return {path for path in tracked_tests(tracked)
            if start in path.parents and fnmatchcase(path.name, selection.pattern)
            and all(parent / "__init__.py" in tracked for parent in path.parents
                    if parent != start and parent.is_relative_to(start))}


def cases(suite):
    for item in suite:
        if isinstance(item, unittest.TestSuite):
            yield from cases(item)
        else:
            yield item


def main():
    from check_architecture import tracked_files

    selection = arguments().parse_args()
    root = Path(__file__).resolve().parents[2]
    issues = []
    tracked = tracked_files(root, issues)
    if issues:
        for issue in issues:
            print(issue, file=sys.stderr)
        return 1
    expected = selected_tests(tracked, selection)
    if not expected:
        print("ARCH-26 discovery selection has no tracked test files", file=sys.stderr)
        return 1
    loader = unittest.TestLoader()
    suite = loader.discover(str(root / selection.start_directory), pattern=selection.pattern,
                            top_level_dir=str(root / selection.top_level_directory)
                            if selection.top_level_directory is not None else None)
    discovered = set()
    for case in cases(suite):
        module = sys.modules.get(case.__class__.__module__)
        filename = getattr(module, "__file__", None)
        if filename:
            path = Path(filename).resolve()
            if path.is_relative_to(root):
                discovered.add(PurePosixPath(path.relative_to(root)))
    missing = expected - discovered
    if loader.errors or missing:
        for error in loader.errors:
            print(error, file=sys.stderr)
        for path in sorted(missing):
            print(f"ARCH-26 {path}: discovered no test cases", file=sys.stderr)
        return 1
    result = unittest.TextTestRunner(verbosity=2 if selection.verbose else 1).run(suite)
    if os.getenv("XPLAT_REQUIRE_ALL_TESTS") == "1" and (result.skipped or result.expectedFailures):
        print("Pinned qualification requires all discovered tests to pass", file=sys.stderr)
        return 1
    return int(not result.wasSuccessful())


if __name__ == "__main__":
    sys.exit(main())
