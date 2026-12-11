"""Exercise the Host Engine with code, platform data and consumer in separate roots."""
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
import unittest

ROOT = Path(__file__).resolve().parents[1]


class HostBoundaryTests(unittest.TestCase):
    def test_core_imports_only_packaged_implementations(self):
        modules = {}
        for path in sorted((ROOT / "xplat_engine").rglob("*.py")):
            relative = path.relative_to(ROOT).with_suffix("")
            if "_platform" in relative.parts:
                continue
            name = ".".join(relative.parts).removesuffix(".__init__")
            modules[name] = path
        dependencies = {key: set() for key in modules}
        for owner, path in modules.items():
            package = owner if path.name == "__init__.py" else owner.rpartition(".")[0]
            for node in ast.walk(ast.parse(path.read_text())):
                if isinstance(node, ast.ImportFrom):
                    base = resolve_name("." * node.level + (node.module or ""), package)
                    names = [base, *(base + "." + alias.name for alias in node.names)]
                elif isinstance(node, ast.Import):
                    names = [alias.name for alias in node.names]
                else:
                    continue
                for name in names:
                    location = f"{owner}:{node.lineno} imports {name}"
                    self.assertNotIn(name.split(".")[0], {"tools", "xplat"}, location)
                    if owner != "xplat_engine.legacy":
                        self.assertFalse(name == "xplat_engine.sdk" or name.startswith("xplat_engine.sdk."),
                                         location)
                    if name in modules and name != owner:
                        dependencies[owner].add(name)
        self.assertEqual(set(TopologicalSorter(dependencies).static_order()), set(modules))

    def test_schema_one_replay_accepts_existing_json_filenames(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            project = work / "field-baseline.manifest"
            shutil.copyfile(ROOT / "examples/host.json", project)
            cmd = [sys.executable, ROOT / "xplat.py", "configure", "--project", project,
                   "--out-dir", work / "out"]
            result = subprocess.run(cmd, cwd=work, text=True, capture_output=True)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertEqual(json.loads((work / "out/platform.lock").read_bytes())["format"], 2)

    def test_external_cli_uses_data_root_without_importing_its_code(self):
        with tempfile.TemporaryDirectory(prefix="xplat separated roots ") as tmp:
            work = Path(tmp)
            engine = work / "engine"
            data = work / "sdk"
            project = work / "consumer"
            shutil.copytree(ROOT / "xplat_engine", engine / "xplat_engine",
                            ignore=shutil.ignore_patterns("_platform", "__pycache__"))
            for name in ("hardware", "profiles", "contracts", "components", "providers", "sdk", "examples/composition"):
                shutil.copytree(ROOT / name, data / name)
            sentinel = data / "xplat.py"
            sentinel.write_text("raise RuntimeError('the SDK data directory was imported')\n")
            env = dict(os.environ, XPLAT_ROOT=str(data))
            bootstrap = ("import sys; sys.path.insert(0, sys.argv.pop(1)); "
                         "from xplat_engine.cli import main; raise SystemExit(main())")

            def run(*args, cwd=work, success=True):
                result = subprocess.run([sys.executable, "-IB", "-c", bootstrap, engine, *args],
                                        cwd=cwd, env=env, capture_output=True, text=True)
                self.assertEqual(result.returncode == 0, success, result.stdout + result.stderr)
                return result.stdout if success else result.stderr

            run("init", project)
            ir = json.loads(run("resolve", cwd=project))
            self.assertEqual(ir["name"], "consumer")
            run("configure", cwd=project)
            lock_file = project / "build/host/platform.lock"
            lock = json.loads(lock_file.read_bytes())
            self.assertIn("host/src/xplat_engine/build.py", lock["engine"])
            self.assertTrue(all(name.startswith("host/src/xplat_engine/") for name in lock["engine"]))
            sentinel.unlink()
            run("target", "list", cwd=project)
            run("doctor", "--target", "host", cwd=project)
            run("test", "--locked", cwd=project)
            self.assertTrue(json.loads(run("verify", cwd=project))["verified"])
            self.assertGreater(json.loads(run("inspect", "--memory", cwd=project))["load_bytes"], 0)
            image = dict(id="console", node="terminal", board=ir["board"], revision=ir["revision"],
                         image=ir["image"], target=ir["target"], profile=ir["profile"],
                         project="project.json", depends_on=[])
            product = project / "product.json"
            product.write_text(json.dumps(dict(schema=1, kind="product", id="terminal", version="1.0.0",
                                                images=[image])))
            run("configure", "--product", product, cwd=project)
            run("build", "--locked", "--product", product, cwd=project)
            module = engine / "host/src/xplat_engine/build.py"
            module.write_bytes(module.read_bytes() + b"\n")
            self.assertIn("lock mismatch: engine", run("build", "--locked", cwd=project, success=False))
