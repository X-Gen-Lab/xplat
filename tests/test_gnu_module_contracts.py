"""Exercise declared ABI and module dependencies with real, separately compiled objects."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from xplat_engine.backends import check_symbol_dependencies, gnu
from xplat_engine.common import build_env

ROOT = Path(__file__).resolve().parents[1]


class ModuleContracts(unittest.TestCase):
    def test_gnu_compiler_detects_incompatible_byte_order_and_representation(self):
        env = build_env()
        actual = gnu.compiler_abi("gcc", [], {}, env)
        opposite = "big" if actual["endianness"] == "little" else "little"
        for key, wrong in (("endianness", opposite), ("c_byte_bits", actual["c_byte_bits"] * 2),
                           ("generic_pointer_bits", actual["generic_pointer_bits"] // 2)):
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, f"GNU ABI {key}"):
                gnu.compiler_abi("gcc", [], {key: wrong}, env)
        self.assertEqual(gnu.compiler_abi("gcc", [], actual, env), actual)
        self.assertEqual(gnu.compiler_abi("gcc", [], {"endianness": "compiler-defined"}, env), actual)

    def test_sibling_header_and_strong_symbol_need_a_declared_dependency(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            packages = {}
            for name in ("alpha", "beta", "app"):
                directory = work / name
                directory.mkdir()
                pkg = dict(schema=2, id=name, kind="component", version="1.0.0", sources=[name + ".c"],
                           headers=[name + ".h"], dependencies=[], provides={}, requires={}, uses=[])
                packages[name] = pkg
                (directory / (name + ".h")).write_text(f"int {name}(void);\n")
            packages["app"]["dependencies"] = ["alpha", "beta"]
            for name, pkg in packages.items():
                (work / name / "component.json").write_text(json.dumps(pkg))
            (work / "project.json").write_text(json.dumps(dict(schema=2, name="standalone", target="host",
                    profile="host", application="app", manifests=[name + "/component.json" for name in packages],
                    providers={})))
            (work / "app/app.c").write_text('#include "beta.h"\nint main(void) { return beta() != 27; }\n')
            (work / "alpha/alpha.c").write_text("int alpha(void) { return 27; }\n")
            body = "int beta(void) { return alpha(); }\n"
            def run(*args):
                return subprocess.run([sys.executable, ROOT / "xplat.py", *args], cwd=work, capture_output=True,
                                      text=True)

            for declaration, diagnostic in (('#include "alpha.h"', "undeclared compiler input"),
                                             ("extern int alpha(void);", "references alpha from alpha")):
                (work / "beta/beta.c").write_text(declaration + "\n" + body)
                rejected = run("build")
                self.assertNotEqual(rejected.returncode, 0, rejected.stdout)
                self.assertIn(diagnostic, rejected.stderr)
                self.assertFalse((work / "build/host/current").exists())
            packages["beta"]["dependencies"] = ["alpha"]
            (work / "beta/component.json").write_text(json.dumps(packages["beta"]))
            (work / "beta/beta.c").write_text('#include "alpha.h"\n' + body)
            accepted = run("test")
            self.assertEqual(accepted.returncode, 0, accepted.stderr)

    def test_optional_hooks_and_target_startup_are_outside_component_edges(self):
        plan = {"modules": ["consumer", "extension"], "module_graph": {"consumer": [], "extension": []},
                "packages": {"consumer": {"sources": ["read.c"]}, "extension": {"sources": ["hooks.c"]}}}
        check_symbol_dependencies(plan, [("read.c", "on_ready", "U"), ("hooks.c", "on_ready", "T"),
                                         ("startup.c", "on_ready", "weak"), ("read.c", "memcpy", "U"),
                                         ("startup.c", "app_start", "U"), ("read.c", "app_start", "T")])
