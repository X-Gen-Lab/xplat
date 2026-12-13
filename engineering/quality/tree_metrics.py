"""Compute software architecture counts from the exact tracked Git blobs."""
import argparse
import ast
import hashlib
import json
from pathlib import Path, PurePosixPath
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
if not __package__:
    sys.path.insert(0, str(ROOT))

from engineering.governance.governance import Tree, git
from engineering.quality.host_dependencies import PACKAGE, imported_names, module_name


def digest(rows):
    return hashlib.sha256(json.dumps(rows, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()


def inventory(tree):
    with subprocess.Popen(["git", "cat-file", "--batch"], cwd=tree.root,
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE) as reader:
        for name, (mode, oid) in sorted(tree.files.items()):
            reader.stdin.write(oid.encode() + b"\n")
            reader.stdin.flush()
            obj, kind, size = reader.stdout.readline().split()
            data = reader.stdout.read(int(size))
            if (oid != obj.decode() or kind != b"blob" or len(data) != int(size)
                    or reader.stdout.read(1) != b"\n"):
                raise ValueError(f"incomplete blob {name}")
            yield PurePosixPath(name), mode.decode(), data
        reader.stdin.close()
        if reader.wait():
            raise ValueError("git cat-file failed")


def summarize(tree, content):
    rows, modules, edges = [], {}, set()
    lines = host_lines = providers = targets = tests = 0
    for path, mode, data in content:
        rows.append([path.as_posix(), mode, len(data), hashlib.sha256(data).hexdigest()])
        if path.suffix in {".h", ".c", ".cpp", ".py", ".sh", ".ld", ".s", ".S"}:
            lines += len(data.splitlines())
        if path.is_relative_to(PACKAGE) and path.suffix == ".py":
            modules[module_name(path)] = (path, ast.parse(data))
            host_lines += len(data.splitlines())
        if path.is_relative_to("tests") and path.match("test_*.py"):
            tests += sum(isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test_")
                         for node in ast.walk(ast.parse(data)))
        providers += path.is_relative_to("platform/providers") and path.name == "provider.json"
        targets += path.parent == PurePosixPath("platform/targets") and path.suffix == ".json"
    if [row[0] for row in rows] != sorted(tree.files):
        raise ValueError("duplicate, missing or unsorted Git path")
    for name, (path, syntax) in modules.items():
        package = name if path.name == "__init__.py" else name.rpartition(".")[0]
        edges.update((name, ref) for _, ref in imported_names(syntax, package, modules)
                     if ref in modules and ref != name)
    return dict(revision=tree.revision, tree=git(tree.root, "rev-parse", tree.revision + "^{tree}").decode().strip(),
                tracked=len(rows), inventory_sha256=digest(rows), source_lines=lines, host_modules=len(modules),
                host_lines=host_lines, import_edges=len(edges), providers=providers, targets=targets,
                python_test_definitions=tests), rows, sorted(edges)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("revision", nargs="?", default="HEAD")
    parser.add_argument("--verify", type=Path)
    parser.add_argument("--details", type=Path)
    args = parser.parse_args()
    tree = Tree(ROOT, args.revision)
    report, rows, imports = summarize(tree, inventory(tree))
    if args.verify and json.loads(args.verify.read_bytes()) != report:
        raise ValueError("declared baseline differs from Git tree")
    if args.details:
        args.details.write_bytes(json.dumps(dict(report=report, files=rows, edges=imports),
                                            indent=2, ensure_ascii=False).encode() + b"\n")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
