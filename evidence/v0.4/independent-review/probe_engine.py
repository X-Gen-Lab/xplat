"""Independent installed-wheel and Python source-boundary checks. Uses a Linux host with GCC."""
import argparse
import ast
from graphlib import TopologicalSorter
from importlib.util import resolve_name
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile


def check_graph(root):
    modules = {}
    for path in sorted((root / "xplat_engine").rglob("*.py")):
        relative = path.relative_to(root)
        if "_platform" in relative.parts:
            continue
        name = ".".join(relative.with_suffix("").parts)
        package = name.rpartition(".")[0]
        modules[package if path.name == "__init__.py" else name] = (package, path)
    graph = {}
    for name, (package, path) in modules.items():
        imports = set()
        for node in ast.walk(ast.parse(path.read_bytes())):
            if isinstance(node, ast.Import):
                imports.update(x.name for x in node.names)
            elif isinstance(node, ast.ImportFrom):
                prefix = "." * node.level + (node.module or "")
                prefix = resolve_name(prefix, package) if node.level else prefix
                imports.add(prefix)
                imports.update(prefix + "." + x.name for x in node.names)
        forbidden = sorted(i for i in imports if i.split(".")[0] in {"tools", "xplat"})
        if forbidden:
            raise ValueError(f"{name} imports repository entry points: {forbidden}")
        graph[name] = (imports & modules.keys()) - {name}
    ordered = tuple(TopologicalSorter(graph).static_order())
    print(f"{len(ordered)} packaged modules, {sum(map(len, graph.values()))} static import edges, acyclic")


def run_child():
    from xplat_engine.cli import main
    from xplat_engine.paths import platform_root

    selected = platform_root()
    sys.argv = [sys.argv[0], *sys.argv[2:]]
    result = main()
    if result:
        raise SystemExit(result)
    for name, module in dict(sys.modules).items():
        path = getattr(module, "__file__", None)
        if name.split(".")[0] in {"xplat", "tools"} or name == "xplat_engine.legacy":
            raise ValueError(f"consumer loaded a maintenance entry point: {name}")
        if path and Path(path).resolve().is_relative_to(selected):
            raise ValueError(f"consumer imported executable Python from SDK data: {path}")


def check_wheel(wheel, root):
    wheel = wheel.resolve(strict=True)
    script = Path(__file__).resolve()
    with tempfile.TemporaryDirectory(prefix="independent xplat consumer ") as directory:
        work = Path(directory)
        venv = work / "venv"
        python = venv / "bin/python"
        env = {name: value for name, value in os.environ.items() if name not in ("PYTHONPATH", "XPLAT_ROOT")}
        subprocess.run([sys.executable, "-m", "venv", "--without-pip", venv], check=True)
        subprocess.run([sys.executable, "-m", "pip", "--python", python, "install", "--no-index", "--no-deps", wheel],
                       check=True, cwd=work, env=env)
        for mode in ("bundled", "external"):
            if mode == "external":
                data = work / "data only"
                for name in ("hardware", "contracts", "profiles", "components", "providers", "examples/composition",
                             "sdk"):
                    shutil.copytree(root / name, data / name, ignore=shutil.ignore_patterns("*.py", "__pycache__"))
                env["XPLAT_ROOT"] = str(data)
            consumer = work / mode
            for arguments in (["init", str(consumer)], ["resolve"], ["configure"], ["build", "--locked"],
                              ["test", "--locked"], ["package", "--locked"], ["verify"]):
                result = subprocess.run([python, "-I", script, "--child", *arguments], env=env,
                                        cwd=consumer if consumer.exists() else work, capture_output=True, text=True)
                if result.returncode:
                    raise ValueError(f"{mode} {arguments}: {result.stderr or result.stdout}")
                if arguments == ["verify"] and json.loads(result.stdout).get("verified") is not True:
                    raise ValueError(result.stdout)
            lock = json.loads((consumer / "build/host/platform.lock").read_bytes())
            if "xplat_engine/build.py" not in lock["engine"]:
                raise ValueError("unexpected engine identity in installed build lock")
            print(f"{mode}: init resolve configure build test package verify, no CLI code from SDK data")


if __name__ == "__main__":
    if sys.argv[1:2] == ["--child"]:
        run_child()
    else:
        parser = argparse.ArgumentParser(description=__doc__)
        parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[3])
        parser.add_argument("--wheel", type=Path)
        options = parser.parse_args()
        check_graph(options.root.resolve())
        if options.wheel:
            check_wheel(options.wheel, options.root.resolve())
