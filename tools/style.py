#!/usr/bin/env python3
"""Validate staged blobs or the committed changes since the given Git base."""
import argparse
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

OWNED_TEXT = {".py", ".c", ".h", ".md", ".json", ".sh", ".yml", ".yaml",
              ".toml", ".cmake", ".ld"}
COMMIT = re.compile(
    r"(?:feat|fix|docs|test|build|ci|chore|refactor|perf|style|revert)"
    r"\([a-z0-9][a-z0-9._/-]*\)!?: \S.+"
)


def git(*args):
    return subprocess.check_output(["git", *args])


def check(base, staged):
    # Resolve the supplied commit or tree to a safe, unambiguous object name.
    if not staged:
        base = git("rev-parse", "--verify", base + "^{tree}").decode().strip()
    revisions = ["--cached"] if staged else [base, "HEAD"]
    changes = git("diff", "--name-only", "-z", "--diff-filter=ACMRT", *revisions, "--")
    errors = []
    formatter = None
    for raw in changes.split(b"\0"):
        if not raw:
            continue
        name = os.fsdecode(raw)
        path = Path(name)
        if path.parts[0] in {"evidence", "packages", "licenses", "vendors"}:
            continue
        if (path.suffix not in OWNED_TEXT and path.name not in
                {"Makefile", "CMakeLists.txt", ".gitignore", ".gitattributes",
                 ".editorconfig", ".clang-format", "pre-commit", "commit-msg"}):
            continue
        data = git("show", (":" if staged else "HEAD:") + name)
        try:
            content = data.decode("utf-8")
        except UnicodeDecodeError:
            errors.append(f"{name}: invalid UTF-8")
            continue
        if "\r" in content or (content and not content.endswith("\n")):
            errors.append(f"{name}: expected LF and a final newline")
        if path.suffix != ".md" and any(s.endswith((" ", "\t")) for s in content.splitlines()):
            errors.append(f"{name}: trailing whitespace")
        if path.suffix in {".c", ".h"}:
            if not formatter:
                formatter = shutil.which("clang-format-14") or shutil.which("clang-format")
                if formatter is None or not re.search(r"\b14\.0\.6\b",
                        subprocess.check_output([formatter, "--version"], text=True)):
                    raise ValueError("changed C/header files need clang-format 14.0.6")
            formatted = subprocess.check_output(
                [formatter, "--style=file", "--assume-filename=" + str(path)], input=data)
            if formatted != data:
                errors.append(f"{name}: differs from clang-format 14.0.6")
    if errors:
        raise ValueError("\n".join(errors))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--staged", action="store_true")
    mode.add_argument("--base")
    mode.add_argument("--message-file", type=Path)
    args = parser.parse_args()
    if args.message_file:
        lines = args.message_file.read_text(encoding="utf-8").splitlines()
        if not lines or not COMMIT.fullmatch(lines[0]):
            raise ValueError("use a Conventional Commit title: type(scope): description")
    else:
        check(args.base, args.staged)


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, subprocess.SubprocessError) as error:
        sys.exit(str(error))
