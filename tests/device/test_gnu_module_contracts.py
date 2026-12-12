"""Exercise declared ABI and module dependencies with real, separately compiled objects."""
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest

from xplat_engine.backends.inputs import check_symbol_dependencies
from xplat_engine.backends import gnu
from xplat_engine.infrastructure.toolchain import build_env
from xplat_engine.backends.gnu_driver import trace_driver
from xplat_engine.infrastructure.tool_inputs import ToolFiles

ROOT = Path(__file__).resolve().parents[2]


class ModuleContracts(unittest.TestCase):
    def test_gnu_explicitly_rejects_lto_from_a_compiler_launcher(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            launcher = work / "board-cc"
            gcc = shlex.quote(shutil.which("gcc"))
            launcher.write_text(f'#!/bin/sh\nexec {gcc} -flto "$@"\n')
            launcher.chmod(0o755)
            (work / "app.c").write_text("int main(void) { return 0; }\n")
            env = build_env()
            with self.assertRaisesRegex(ValueError, "does not support link-time optimization"):
                trace_driver([launcher, "-c", "app.c", "-o", "app.o"], work, env,
                             ToolFiles(env), [("cc1",), ("as",)])

    def test_collect2_linker_selected_by_a_board_driver_is_locked(self):
        with tempfile.TemporaryDirectory(prefix="xplat-link-tool-") as tmp:
            work = Path(tmp)
            layout = work / "board-tools"
            layout.mkdir()
            gcc = shlex.quote(shutil.which("gcc"))
            ld = shlex.quote(shutil.which("ld"))
            driver = work / "board-cc"
            driver.write_text("#!/bin/sh\n"
                              'for arg do case "$arg" in -Wl,-Map,image/link.map) '
                              f'exec {gcc} {shlex.quote("-B" + str(layout) + "/")} "$@";; esac; done\n'
                              f'exec {gcc} "$@"\n')
            driver.chmod(0o755)
            linker = layout / "ld"

            def change_linker(value):
                linker.write_text(f'#!/bin/sh\nexec {ld} --defsym=reading={value} "$@"\n')
                linker.chmod(0o755)

            target = json.loads((ROOT / "platform/targets/host.json").read_bytes())
            target.update(id="lab", board="lab")
            target["config"]["tools"]["gcc"] = driver.name
            (work / "target.json").write_text(json.dumps(target))
            (work / "app.json").write_text(json.dumps(dict(schema=2, id="app", kind="component", version="1.0.0",
                    sources=["app.c"], headers=[], dependencies=[], provides={}, requires={}, uses=[])))
            (work / "project.json").write_text(json.dumps(dict(schema=2, name="sample", target="lab", profile="host",
                    application="app", target_manifests=["target.json"], manifests=["app.json"], providers={})))
            (work / "app.c").write_text('extern const char reading[];\n'
                                       'int main(void) { return (unsigned long)reading; }\n')
            env = dict(os.environ, PATH=str(work) + os.pathsep + os.environ["PATH"])

            def run(*args):
                return subprocess.run([sys.executable, ROOT / "xplat.py", *args], cwd=work, env=env,
                                      capture_output=True, text=True)

            change_linker(17)
            first = run("build")
            self.assertEqual(first.returncode, 0, first.stderr)
            current = work / "build/lab/current"
            image = current.resolve()
            self.assertEqual(subprocess.run([current / "app.elf"]).returncode, 17)
            change_linker(23)
            stale = run("build", "--locked")
            self.assertNotEqual(stale.returncode, 0, stale.stdout)
            self.assertIn("lock mismatch", stale.stderr)
            self.assertEqual(current.resolve(), image)
            configured = run("configure")
            self.assertEqual(configured.returncode, 0, configured.stderr)
            regenerated = run("build", "--locked")
            self.assertEqual(regenerated.returncode, 0, regenerated.stderr)
            self.assertEqual(subprocess.run([current / "app.elf"]).returncode, 23)

    def test_board_table_and_embedded_blob_are_frozen_inputs(self):
        with tempfile.TemporaryDirectory(prefix="xplat board ") as tmp:
            work = Path(tmp)
            target = json.loads((ROOT / "platform/targets/host.json").read_bytes())
            target.update(id="lab", board="lab", files={"linker": "layout.ld"})
            (work / "app.json").write_text(json.dumps(dict(schema=2, id="app", kind="component", version="1.0.0",
                    sources=["app.c"], headers=[], dependencies=[], provides={}, requires={}, uses=[])))
            (work / "project.json").write_text(json.dumps(dict(schema=2, name="sample", target="lab",
                    profile="host", application="app", target_manifests=["target.json"],
                    manifests=["app.json"], providers={})))
            (work / "table.ld").write_text("SECTIONS { .board : { calibration = ABSOLUTE(17); } } INSERT AFTER .text;\n")
            # A normal linker or assembler can open an untracked data file by its absolute name.
            (work / "layout.ld").write_text(f'INCLUDE "{work}/table.ld"\n')
            (work / "cal.bin").write_bytes(bytes([23]))
            main = ('#include <stdint.h>\nextern const unsigned char calibration[], data[];\n'
                    '__asm__(".pushsection .rodata\\n.globl data\\ndata:\\n.incbin \\"CAL_FILE\\"\\n.popsection");\n'
                    'int main(void) { return (uintptr_t)calibration != 17 || data[0] != 23; }\n')
            (work / "app.c").write_text(main.replace("CAL_FILE", str(work / "cal.bin")))
            (work / "target.json").write_text(json.dumps(target))
            def run(*args):
                return subprocess.run([sys.executable, ROOT / "xplat.py", *args], cwd=work, capture_output=True,
                                      text=True)

            rejected = run("test")
            self.assertNotEqual(rejected.returncode, 0)
            self.assertIn("undeclared GNU assembler input", rejected.stderr)
            target["files"]["calibration"] = "cal.bin"
            (work / "target.json").write_text(json.dumps(target))
            (work / "app.c").write_text(main.replace("CAL_FILE", "project/cal.bin"))
            rejected = run("test")
            self.assertNotEqual(rejected.returncode, 0)
            self.assertIn("undeclared GNU linker input", rejected.stderr)
            self.assertFalse((work / "build/lab/current").exists())
            target["files"]["addresses"] = "table.ld"
            (work / "target.json").write_text(json.dumps(target))
            (work / "layout.ld").write_text("INCLUDE table.ld\n")
            accepted = run("test")
            self.assertEqual(accepted.returncode, 0, accepted.stderr)
            current = (work / "build/lab/current").resolve()
            for name in ("table.ld", "cal.bin"):
                path = work / name
                before = path.read_bytes()
                path.write_bytes(before + b"\n")
                stale = run("test", "--locked")
                self.assertNotEqual(stale.returncode, 0)
                self.assertIn("lock input digest changed", stale.stderr)
                self.assertEqual((work / "build/lab/current").resolve(), current)
                path.write_bytes(before)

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
            definition = work / "alpha/alpha.c"
            definition.write_text("int alpha(void) { return 27; }\n")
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
            definition.write_text("__attribute__((weak)) int alpha(void) { return 27; }\n")
            rejected = run("build")
            self.assertNotEqual(rejected.returncode, 0, rejected.stdout)
            self.assertIn("references alpha from alpha", rejected.stderr)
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

    def test_a_strong_definition_overrides_a_reachable_weak_default(self):
        plan = {"modules": ["default", "consumer", "other"],
                "module_graph": {"default": [], "consumer": ["default"], "other": []},
                "packages": {name: {"sources": [name + ".c"]} for name in ("default", "consumer", "other")}}
        with self.assertRaisesRegex(ValueError, "references reading from other"):
            check_symbol_dependencies(plan, [("consumer.c", "reading", "U"), ("default.c", "reading", "weak"),
                                             ("other.c", "reading", "T")])
