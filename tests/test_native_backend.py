"""Native providers must consume the exact source closure and pinned clean SDK."""
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import tempfile
import unittest

from xplat_engine.backends import native


class NativeBackendTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("gcc") and shutil.which("g++"), "native GNU toolchain required")
    def test_compiler_identity_follows_launchers_to_gnu_programs(self):
        gcc = Path(shutil.which("gcc")).resolve()
        with tempfile.TemporaryDirectory() as work:
            launcher = Path(work) / "board-gcc"
            launcher.write_text("#!/bin/sh\nexec " + shlex.quote(str(gcc)) + ' "$@"\n')
            launcher.chmod(0o755)
            programs = native.compiler_programs({"cc": launcher, "cxx": shutil.which("g++")}, os.environ)
            self.assertEqual(programs["cc_driver"], gcc)
            for name in ("cc1", "as", "collect2", "ld", "nm"):
                with self.subTest(name=name):
                    selected = subprocess.check_output([gcc, "-print-prog-name=" + name], text=True).strip()
                    self.assertEqual(programs[name], Path(shutil.which(selected)).resolve())

    def test_source_inventory_rejects_missing_or_extra_project_unit(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            build = root / "build"
            build.mkdir()
            (root / "project").mkdir()
            for name in ("app.c", "extra.c"):
                (root / "project" / name).touch()
            db = build / "compile_commands.json"
            rows = [dict(directory=str(build), file=str(root / "project/app.c"), output="obj.o")]
            db.write_text(json.dumps(rows))
            self.assertEqual(set(native.project_units(root, build, ["project/app.c"])), {"obj.o"})
            with self.assertRaisesRegex(ValueError, "source closure"):
                native.project_units(root, build, ["project/app.c", "project/extra.c"])
            rows.append(dict(directory=str(build), file=str(root / "project/extra.c"), output="other.o"))
            db.write_text(json.dumps(rows))
            with self.assertRaisesRegex(ValueError, "source closure"):
                native.project_units(root, build, ["project/app.c"])

    def test_project_compiler_must_match_locked_tool(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            build = root / "build"
            build.mkdir()
            (root / "project").mkdir()
            source = root / "project/app.c"
            source.touch()
            rows = [dict(directory=str(build), file=str(source), output="obj.o",
                         arguments=["/usr/bin/false", "-c", str(source), "-o", "obj.o"])]
            (build / "compile_commands.json").write_text(json.dumps(rows))
            with self.assertRaisesRegex(ValueError, "undeclared compiler"):
                native.project_units(root, build, ["project/app.c"], Path("/usr/bin/true"))

    @unittest.skipUnless(shutil.which("cmake"), "CMake is required for the launcher fixture")
    def test_cmake_launchers_lock_the_real_program(self):
        with tempfile.TemporaryDirectory() as work:
            engine = shutil.which("cmake")
            directory = Path(work)
            selected = []
            for name in ("first", "second"):
                wrapper = directory / name
                wrapper.write_text("#!/bin/sh\n# " + name + "\nexec " + shlex.quote(engine) + ' "$@"\n')
                wrapper.chmod(0o755)
                selected.append(native.cmake_program(wrapper, os.environ))
            self.assertEqual(selected[0], selected[1])
            self.assertTrue(selected[0].is_file())
            self.assertNotEqual(selected[0].parent, directory)

    def test_sdk_identity_rejects_wrong_commit_and_dirty_files(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            subprocess.run(["git", "init", "-q", root], check=True)
            (root / "sdk.c").write_text("/* sdk */\n")
            def run(*args):
                return subprocess.check_output(["git", "-C", root, *args], text=True).strip()

            run("add", ".")
            run("-c", "user.name=test", "-c", "user.email=test@example.invalid", "commit", "-qm", "sdk")
            commit = run("rev-parse", "HEAD")
            self.assertEqual(native.sdk_identity(root, commit)["commit"], commit)
            with self.assertRaisesRegex(ValueError, "commit"):
                native.sdk_identity(root, "f" * 40)
            (root / "sdk.c").write_text("modified")
            with self.assertRaisesRegex(ValueError, "dirty"):
                native.sdk_identity(root, commit)

    def test_map_preserves_symbols_and_similar_paths_when_normalizing_roots(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            tools = {"sdk": root / "sdk", "cc": root / "toolchain/bin/cc"}
            src, dest = root / "input.map", root / "output.map"
            src.write_text(f"0x15 symbol {root}/sdk/lib.a\n{root}/sdk-old/source {root}/toolchain/bin/../lib\n")
            native.copy_link_map(src, dest, root / "stage", tools)
            self.assertEqual(dest.read_text(),
                             f"0x15 symbol /XPLAT_SDK/lib.a\n{root}/sdk-old/source /XPLAT_TOOLCHAIN/bin/../lib\n")

    def test_native_paths_are_literal_and_ambiguous_flags_rejected(self):
        self.assertEqual(native.cmake_string('ab${c}'), '[=[ab${c}]=]')
        with self.assertRaisesRegex(ValueError, "CMake path"):
            native.cmake_string('quote]=]inside')
