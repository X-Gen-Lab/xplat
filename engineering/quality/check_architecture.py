#!/usr/bin/env python3
"""Enforce tracked-source architecture constraints in a Git checkout."""
import argparse
from collections import Counter
import hashlib
import os
from pathlib import Path, PurePosixPath
import re
import shlex
import subprocess
import sys

from host_dependencies import PACKAGE, module_graph
from platform_dependencies import check_platform, read_json
from test_discovery import arguments as discovery_arguments, selected_tests, tracked_tests


ROOTS = {"host", "platform", "examples", "products", "tests", "engineering", "docs", "licenses"}
ROOT_FILES = {
    ".clang-format", ".editorconfig", ".gitattributes", ".gitignore", "AGENTS.md",
    "CONTRIBUTING.md", "README.md", "VERSION", "pyproject.toml", "setup.py", "xplat.py",
}
PLATFORM_OWNERS = {"components", "contracts", "dependencies", "hardware", "profiles", "providers", "schemas", "targets"}
ENGINEERING_OWNERS = {"ci", "documentation", "governance", "history", "quality", "records", "release", "scripts"}
DISCOURAGED = {"backup", "misc", "new", "old", "scripts2", "temp", "v2"}
ARTIFACT_SUFFIX = {
    ".a", ".bin", ".elf", ".gz", ".hex", ".log", ".map", ".o", ".pyc", ".so",
    ".srec", ".tar", ".uf2", ".ufi", ".whl", ".xz", ".zip",
}
ARTIFACT_FILE = {"compile_commands.json", "platform.lock", "target.lock"}
INVENTORY = PurePosixPath("host/packaging/files.txt")
EXCEPTIONS = PurePosixPath("engineering/quality/exceptions.json")
CHECK_RUNNER = PurePosixPath("engineering/ci/check.sh")
EXCEPTION_KINDS = {
    "artifact": 2, "naming": 1, "distribution": 1, "host-edge": 2, "host-cycle-edge": 2,
    "dynamic-import": 2, "import-path": 2, "module-ownership": 2,
}


def result(command, root):
    proc = subprocess.run(command, cwd=root, capture_output=True, check=False)
    if proc.returncode:
        raise ValueError(proc.stderr.decode(errors="replace").strip())
    return proc.stdout


def tracked_files(root, issues):
    tracked = set()
    index = result(["git", "ls-files", "--stage", "-z"], root)
    for record in index.split(b"\0"):
        if not record:
            continue
        info, filename = record.split(b"\t", 1)
        mode, _, stage = info.split()
        path = PurePosixPath(os.fsdecode(filename))
        source = root / path
        if mode not in {b"100644", b"100755"} or stage != b"0" or source.resolve() != source or not source.is_file():
            issues.append(f"ARCH-01 {path}: tracked path must be a regular checkout file with a resolved index entry")
        else:
            tracked.add(path)
    return tracked


class Exceptions:
    def __init__(self, root, tracked, issues):
        self.entries = set()
        self.used = set()
        if EXCEPTIONS not in tracked:
            return
        try:
            config = read_json(root / EXCEPTIONS)
            if config.keys() != {"schema", "exceptions", "pinned_artifacts"} or config["schema"] != 1:
                raise ValueError("expected exception schema 1")
            for row in config["pinned_artifacts"]:
                fields = {"decision", "reason", "exit", "files"}
                if row.keys() != fields:
                    raise ValueError("archive group must have decision, reason, exit and files")
                self.metadata(row, tracked)
                for path, digest in row["files"].items():
                    if not re.fullmatch(r"[0-9a-f]{64}", digest):
                        raise ValueError(f"archive {path!r} must have a SHA-256 digest")
                    self.register("artifact", [path, digest])
            for entry in config["exceptions"]:
                fields = {"kind", "values", "decision", "reason", "exit"}
                if entry.keys() != fields:
                    raise ValueError("exception must have kind, values, decision, reason and exit")
                self.metadata(entry, tracked)
                self.register(entry["kind"], entry["values"])
        except (AttributeError, OSError, TypeError, ValueError) as error:
            issues.append(f"ARCH-29 {EXCEPTIONS}: {error}")

    @staticmethod
    def metadata(entry, tracked):
        decision = PurePosixPath(entry["decision"])
        if not decision.is_relative_to("docs/decisions") or decision not in tracked:
            raise ValueError(f"exception must reference a tracked architecture decision: {decision}")
        if not all(isinstance(entry[key], str) and entry[key].strip() for key in ("reason", "exit")):
            raise ValueError("exception must state a reason and exit condition")

    def register(self, kind, values):
        if kind not in EXCEPTION_KINDS or not isinstance(values, list) or len(values) != EXCEPTION_KINDS[kind]:
            raise ValueError(f"unexpected exception kind or key size: {kind}")
        if any(not isinstance(item, str) or not item or re.search(r"[*?\[\]]", item) for item in values):
            raise ValueError(f"{kind} exception must name concrete values")
        record = (kind, *values)
        if record in self.entries:
            raise ValueError(f"duplicate exception {record}")
        self.entries.add(record)

    def accept(self, kind, *values):
        record = (kind, *values)
        if record not in self.entries:
            return False
        self.used.add(record)
        return True

    def reject_stale(self, issues):
        for entry in sorted(self.entries - self.used):
            issues.append("ARCH-29 unused exception " + " ".join(entry))


def check_layout(root, tracked, issues, exceptions):
    directories = {parent for path in tracked for parent in path.parents}
    for name in sorted(ROOTS - {str(path) for path in directories}):
        issues.append(f"ARCH-01 {name}: expected a tracked top-level owner")
    for path in sorted(tracked):
        parts = path.parts
        if len(parts) == 1:
            if path.name not in ROOT_FILES:
                issues.append(f"ARCH-01 {path}: unexpected top-level file")
            continue
        first, owner = parts[:2]
        if first not in ROOTS | {".github", ".githooks"}:
            issues.append(f"ARCH-01 {path}: unexpected top-level directory")
        if first == "host" and owner not in {"src", "packaging"}:
            issues.append(f"ARCH-01 {path}: Host source or packaging owner required")
        if first == "host" and owner == "src" and not path.is_relative_to(PACKAGE):
            issues.append(f"ARCH-01 {path}: Host source must belong to xplat_engine")
        if first == "platform" and owner not in PLATFORM_OWNERS:
            issues.append(f"ARCH-01 {path}: unknown Platform owner")
        if first == "engineering" and owner not in ENGINEERING_OWNERS:
            issues.append(f"ARCH-01 {path}: unknown Engineering owner")
        if path.is_relative_to(PACKAGE) and path.suffix == ".py":
            invalid = next((part for part in path.relative_to(PACKAGE).with_suffix("").parts
                            if not re.fullmatch(r"[a-z_][a-z0-9_]*", part)), None)
            if invalid:
                issues.append(f"ARCH-01 {path}: Host module names must be snake_case")
        if first in {"host", "platform", "examples", "products"} and any(p in DISCOURAGED for p in parts[1:-1]):
            issues.append(f"ARCH-01 {path}: choose a directory name that identifies its responsibility")
        active = first in {"platform", "examples", "products"}
        if active and path.suffix in {".c", ".h"} and not re.fullmatch(r"[a-z][a-z0-9_]*", path.stem):
            if not exceptions.accept("naming", str(path)):
                issues.append(f"ARCH-01 {path}: C file names must be snake_case")
        if first == "docs" and owner in {"architecture", "decisions", "guides", "reference", "specifications"}:
            if path.suffix == ".md" and path.name != "README.md" and not re.fullmatch(r"[a-z0-9-]+", path.stem):
                issues.append(f"ARCH-18 {path}: current documentation filenames must be kebab-case")
        if path.suffix in ARTIFACT_SUFFIX or path.name in ARTIFACT_FILE or set(parts) & {"__pycache__", "dist", ".venv"}:
            digest = hashlib.sha256((root / path).read_bytes()).hexdigest()
            if not exceptions.accept("artifact", str(path), digest):
                issues.append(f"ARCH-17 {path}: tracked generated output or archive ({digest})")
    return directories


def check_distribution(root, tracked, issues, exceptions):
    if INVENTORY not in tracked:
        issues.append(f"ARCH-17 {INVENTORY}: distribution inventory must be tracked")
        return
    entries = (root / INVENTORY).read_text(encoding="utf-8").splitlines()
    if not entries or entries != sorted(set(entries)):
        issues.append(f"ARCH-17 {INVENTORY}: expected nonempty sorted unique paths")
    included = set()
    for entry in entries:
        path = PurePosixPath(entry)
        if entry != path.as_posix() or path not in tracked:
            issues.append(f"ARCH-17 {INVENTORY}: {entry!r} is not a tracked repository path")
            continue
        included.add(path)
        owns = path.is_relative_to(PACKAGE) or path.parts[0] in {"platform", "examples", "products", "licenses"}
        if not owns and not exceptions.accept("distribution", str(path)):
            issues.append(f"ARCH-16 {INVENTORY}: {path} belongs outside the formal distribution")
    formal = {path for path in tracked if path.is_relative_to(PACKAGE) and path.suffix == ".py"}
    for path in sorted(formal - included):
        issues.append(f"ARCH-03 {INVENTORY}: formal Host source missing from installation: {path}")


def check_test_discovery(root, tracked, issues):
    selections = []
    tests = PurePosixPath("tests")
    collisions = sorted(name for name in ROOTS if tests / name / "__init__.py" in tracked)
    runner = ["python3", "engineering/quality/test_discovery.py"]
    parser = discovery_arguments()
    parser.exit_on_error = False
    if CHECK_RUNNER in tracked:
        for line in (root / CHECK_RUNNER).read_text(encoding="utf-8").splitlines():
            if not line.lstrip().startswith(("python3 engineering/quality/test_discovery.py ",
                                             "python3 -m unittest discover ", "python -m unittest discover ")):
                continue
            words = shlex.split(line, comments=True)
            if words[:2] != runner:
                issues.append(f"ARCH-26 {CHECK_RUNNER}: use the checked unittest discovery runner")
                continue
            try:
                selection = parser.parse_args(words[2:])
            except (argparse.ArgumentError, SystemExit):
                issues.append(f"ARCH-26 {CHECK_RUNNER}: invalid unittest discovery arguments")
                continue
            selections.append(selection)
            if selection.start_directory == tests and collisions and selection.top_level_directory != PurePosixPath("."):
                issues.append(f"ARCH-26 {CHECK_RUNNER}: set unittest -t . for test packages that "
                              f"shadow repository names: {', '.join(collisions)}")
    if not any(selection.start_directory == tests for selection in selections):
        issues.append(f"ARCH-26 {CHECK_RUNNER}: include a unittest discovery pass rooted at tests")
    counts = Counter(path for selection in selections for path in selected_tests(tracked, selection))
    for path in sorted(tracked_tests(tracked)):
        if counts[path] != 1:
            issues.append(f"ARCH-26 {path}: expected one unittest discovery pass, found {counts[path]}")


def check(root):
    issues = []
    tracked = tracked_files(root, issues)
    exceptions = Exceptions(root, tracked, issues)
    directories = check_layout(root, tracked, issues, exceptions)
    edges = module_graph(root, tracked, issues, exceptions)
    check_platform(root, tracked, directories, issues, exceptions)
    check_distribution(root, tracked, issues, exceptions)
    check_test_discovery(root, tracked, issues)
    exceptions.reject_stale(issues)
    return issues, len(tracked), len(edges), sum(len(values) for values in edges.values())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, default=Path(__file__).resolve().parents[2])
    args = parser.parse_args()
    try:
        issues, tracked, modules, edges = check(args.repo.resolve())
    except (OSError, ValueError) as error:
        print(f"Architecture check failed: {error}", file=sys.stderr)
        return 1
    if issues:
        for issue in issues:
            print(issue, file=sys.stderr)
        return 1
    print(f"Architecture checks passed for {tracked} tracked files and {modules} Host modules ({edges} import edges).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
