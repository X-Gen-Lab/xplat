"""Native providers must consume the exact source closure and pinned clean SDK."""
from contextlib import ExitStack
import json
import os
import runpy
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from xplat_engine.backends import native
from xplat_engine.backends.native.firmware import ram_usage
from xplat_engine.model.build import check_budget
from xplat_engine.infrastructure.toolchain import build_env
from xplat_engine.verification.executors import esp32s3_qemu
from xplat_engine.infrastructure.tool_inputs import ToolFiles


class NativeBackendTests(unittest.TestCase):
    def test_idf_ram_physical_regions_and_load_copies_are_distinct(self):
        banks = {name: {"used": value} for name, value in
                 (("Flash", 560160), ("DIRAM", 83432), ("HP core RAM", 74), ("LP RAM", 24))}
        sections = [dict(name=name, flags=["LOAD", flag], file_payload_bytes=size)
                    for name, flag, size in ((".spm.data", "DATA", 56), (".spm.text", "CODE", 18),
                                             (".flash.text", "CODE", 4096), (".dram0.data", "DATA", 12))]
        data = ram_usage(banks, sections)
        self.assertEqual(data["internal_ram_bytes"], 83506)
        self.assertEqual(data["retention_ram_bytes"], 24)
        self.assertEqual(data["static_ram_bytes"], 83530)
        self.assertEqual(data["ram_code_copy_bytes"], 18)
        self.assertEqual(data["initialized_ram_copy_bytes"], 68)
        self.assertEqual(data["ram_load_bytes"], 86)
        check_budget({"target": "p4", "budget": {"static_ram_bytes": 83530}}, data)
        with self.assertRaisesRegex(ValueError, "exceeds budget"):
            check_budget({"target": "p4", "budget": {"static_ram_bytes": 83529}}, data)
        c5 = ram_usage({"HP SRAM": {"used": 134566}, "LP SRAM": {"used": 24}}, [])
        self.assertEqual(c5["internal_ram_bytes"], 134566)
        self.assertEqual(c5["static_ram_bytes"], 134590)
        unknown = ram_usage({**banks, "undocumented": {"used": 100}}, sections)
        self.assertNotIn("static_ram_bytes", unknown)
        with self.assertRaisesRegex(ValueError, "cannot measure"):
            check_budget({"budget": {"static_ram_bytes": 1000000}}, unknown)
        with self.assertRaisesRegex(ValueError, "unclassified"):
            ram_usage(banks, [{**sections[0], "name": ".unknown.data"}])

    @unittest.skipUnless(shutil.which("gcc") and shutil.which("ar"), "requires GNU compiler and archiver")
    def test_native_runtime_follows_the_driver_and_rejects_other_link_inputs(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            runtime = work / "runtime"
            runtime.mkdir()
            archive = runtime / "libgcc.a"
            obj = work / "routine.o"
            gcc = shutil.which("gcc")
            launcher = work / "board-cc"
            launcher.write_text(f'#!/bin/sh\nexec {shlex.quote(gcc)} {shlex.quote("-B" + str(runtime) + "/")} "$@"\n')
            launcher.chmod(0o755)
            env = build_env()
            config = {"framework": "zephyr"}
            stage = work / "stage"
            stage.mkdir()

            def build_archive(value):
                subprocess.run([gcc, "-x", "c", "-c", "-", "-o", obj],
                               input=f"int routine(void) {{ return {value}; }}\n", text=True, check=True)
                subprocess.run(["ar", "rcs", archive, obj], check=True)

            def selected():
                return native.compiler_runtime_inputs(config, {"cc": launcher, "observed": ToolFiles(env)}, env)

            build_archive(17)
            previous, runtime_paths = selected()
            self.assertIn(archive, runtime_paths)
            build_archive(23)
            current, _ = selected()
            self.assertNotEqual(previous["default/libgcc.a"], current["default/libgcc.a"])
            map_file = stage / "link.map"
            tools = {"sdk": work / "sdk", "runtime_paths": runtime_paths}
            map_file.write_text(f"LOAD {archive}\n")
            native.audit_linker_inputs(map_file, stage, stage, tools)
            map_file.write_text(f"LOAD {obj}\n")
            with self.assertRaisesRegex(ValueError, "undeclared native linker input"):
                native.audit_linker_inputs(map_file, stage, stage, tools)

    @unittest.skipUnless(shutil.which("gcc"), "requires GNU compiler")
    def test_idf_nano_runtime_is_resolved_per_driver_without_allowing_its_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            runtime = work / "runtime"
            runtime.mkdir()
            gcc = shlex.quote(shutil.which("gcc"))
            launcher = work / "target-gcc"
            launcher.write_text(f'#!/bin/sh\nexec {gcc} {shlex.quote("-B" + str(runtime) + "/")} "$@"\n')
            launcher.chmod(0o755)
            env = build_env()
            observed = ToolFiles(env)
            tools = {"cc": launcher, "machine": "xtensa-esp-elf", "observed": observed, "sdk": work / "sdk"}
            for name in ("nano.specs", "libc_nano.a", "libg_nano.a", "libm_nano.a", "unselected.a"):
                (runtime / name).write_bytes(name.encode())
            current, tools["runtime_paths"] = native.compiler_runtime_inputs(
                {"framework": "esp-idf", "board": "esp32s3"}, tools, env)
            self.assertIn("default/nano.specs", current)
            self.assertIn("no-rtti/libc_nano.a", current)
            stage = work / "stage"
            stage.mkdir()
            link = stage / "link.map"
            link.write_text(f"LOAD {runtime}/libc_nano.a\nLOAD {runtime}/libm_nano.a\n")
            native.audit_linker_inputs(link, stage, stage, tools)
            link.write_text(f"LOAD {runtime}/unselected.a\n")
            with self.assertRaisesRegex(ValueError, "undeclared native linker input"):
                native.audit_linker_inputs(link, stage, stage, tools)
            (runtime / "libc_nano.a").write_bytes(b"modified")
            with self.assertRaisesRegex(ValueError, "tool input changed"):
                observed.verify()

    def test_native_system_headers_are_portable_and_guarded(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            first, second = work / "first", work / "relocated"
            first.mkdir()
            (first / "native.h").write_text("#define GAIN 17\n")
            (first / "optional.h").symlink_to("native.h")
            shutil.copytree(first, second, symlinks=True)
            observed = ToolFiles(build_env())
            initial, paths = native.include_inputs([first], observed)
            self.assertEqual(paths, {first / "native.h"})
            self.assertEqual(initial, native.include_inputs([second], observed)[0])
            (second / "native.h").write_text("#define GAIN 23\n")
            with self.assertRaisesRegex(ValueError, "tool input changed"):
                observed.verify()
            self.assertNotEqual(initial, native.include_inputs([second], ToolFiles(build_env()))[0])
            (first / "optional.h").unlink()
            self.assertNotEqual(initial, native.include_inputs([first], observed)[0])

    def test_nested_include_aliases_remain_visible_and_cycles_are_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            nested = root / "headers"
            nested.mkdir()
            (nested / "config.h").write_bytes(b"#define LEVEL 3\n")
            observed = ToolFiles(build_env())
            before, paths = native.include_inputs([root], observed)
            (root / "compat").symlink_to("headers", target_is_directory=True)
            after, repeated = native.include_inputs([root], observed)
            self.assertNotEqual(before, after)
            self.assertEqual(paths, repeated)
            (nested / "again").symlink_to("..", target_is_directory=True)
            with self.assertRaisesRegex(ValueError, "cyclic native compiler include"):
                native.include_inputs([root], observed)

    def test_python_package_drift_with_the_same_version(self):
        with tempfile.TemporaryDirectory() as work:
            envdir = Path(work) / "env"
            subprocess.run([sys.executable, "-m", "venv", "--without-pip", envdir], check=True)
            python = envdir / "bin/python"
            site = Path(subprocess.check_output([python, "-c", "import sysconfig; print(sysconfig.get_path('purelib'))"],
                                                text=True).strip())
            metadata = site / "sensor-1.0.dist-info"
            metadata.mkdir()
            (metadata / "METADATA").write_text("Name: sensor\nVersion: 1.0\n")
            (metadata / "RECORD").write_text("sensor.py,,\nsensor-1.0.dist-info/METADATA,,\n")
            module = site / "sensor.py"
            module.write_text("gain = 1\n")
            before = native.python_identity(python, os.environ)
            stamp = module.stat()
            read_gain = ["-c", "import sensor; print(sensor.gain)"]
            self.assertEqual(subprocess.check_output([python, "-I", *read_gain], text=True).strip(), "1")
            module.write_text("gain = 2\n")
            # Installers can preserve mtime, leaving a timestamp cache with the same source size.
            os.utime(module, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
            stage = Path(work) / "stage"
            stage.mkdir()
            build = native.native_env({"framework": "zephyr"}, stage, {"sdk": Path(work)}, os.environ)
            self.assertEqual(subprocess.check_output([python, *read_gain], env=build, text=True).strip(), "2")
            after = native.python_identity(python, os.environ)
            self.assertEqual(before["python_packages_sha256"], after["python_packages_sha256"])
            self.assertNotEqual(before["python_distributions"], after["python_distributions"])
            module.unlink()
            with self.assertRaisesRegex(ValueError, "missing installed plugin file sensor.py"):
                native.python_identity(python, os.environ)

    def test_cmake_configuration_binds_the_modules_it_read(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            project = root / "stage/project"
            build = root / "stage/build"
            reply = build / ".cmake/api/v1/reply"
            reply.mkdir(parents=True)
            project.mkdir()
            cmake = root / "cmake"
            cmake.mkdir()
            module = cmake / "module.cmake"
            module.write_text("set(mode 1)")
            (reply / "index-fixture.json").write_text(json.dumps(
                {"cmake": {"paths": {"root": str(cmake)}}, "reply": {"cmakeFiles-v1": {"jsonFile": "inputs.json"}}}))
            data = reply / "inputs.json"
            data.write_text(json.dumps({"inputs": [{"path": str(module)}]}))
            before = native.cmake_inputs(build, project, root / "sdk")
            module.write_text("set(mode 2)")
            self.assertNotEqual(before, native.cmake_inputs(build, project, root / "sdk"))
            data.write_text(json.dumps({"inputs": [{"path": str(root / "unregistered.cmake")}]}))
            with self.assertRaisesRegex(ValueError, "undeclared native CMake input"):
                native.cmake_inputs(build, project, root / "sdk")

    def test_requested_kconfig_must_take_effect(self):
        with tempfile.TemporaryDirectory() as work:
            fragment = Path(work) / "prj.conf"
            effective = Path(work) / ".config"
            fragment.write_text('CONFIG_PRINTK=n\nCONFIG_PORT=0x010\nCONFIG_NAME="bus 1"\nCONFIG_UNUSED=n\n')
            effective.write_text('# CONFIG_PRINTK is not set\nCONFIG_PORT=16\nCONFIG_NAME="bus 1"\n')
            native.check_kconfig(fragment, effective)
            effective.write_text('CONFIG_PRINTK=y\nCONFIG_PORT=16\nCONFIG_NAME="bus 1"\n')
            with self.assertRaisesRegex(ValueError, "CONFIG_PRINTK: requested 'n', effective 'y'"):
                native.check_kconfig(fragment, effective)

    def test_postflight_rechecks_native_configuration_and_tools(self):
        with tempfile.TemporaryDirectory() as work, ExitStack() as fixed:
            root = Path(work)
            stage = root / "stage"
            project = stage / "native-project"
            build = stage / "native-build"
            reply = build / ".cmake/api/v1/reply"
            reply.mkdir(parents=True)
            project.mkdir()
            effective = build / "zephyr/.config"
            effective.parent.mkdir()
            effective.write_text("CONFIG_PRINTK=n\n")
            cmake = root / "cmake"
            cmake.mkdir()
            module = cmake / "module.cmake"
            module.write_text("set(mode 1)\n")
            (reply / "index-fixture.json").write_text(json.dumps(
                {"cmake": {"paths": {"root": str(cmake)}}, "reply": {"cmakeFiles-v1": {"jsonFile": "inputs.json"}}}))
            (reply / "inputs.json").write_text(json.dumps({"inputs": [{"path": str(module)}]}))
            sdk = root / "sdk"
            inputs = native.configuration_inputs(build, project, sdk, False)
            inputs["source_commands_sha256"] = "commands"
            prepared = native.NativeBuild(build, {}, {}, inputs)
            tools = {"sdk": sdk, "observed": ToolFiles({}), "include_digests": {}, "runtime_digests": {},
                     "runtime_paths": set(), "sdk_record": {}, "python": Path(sys.executable), "python_record": {}}
            for name, result in {
                "native_config": {"framework": "zephyr", "sdk_commit": "example"},
                "configured_units": ({}, "commands"), "compiler_include_roots": [], "include_inputs": ({}, set()),
                "compiler_runtime_inputs": ({}, set()), "sdk_identity": {}, "python_identity": {},
            }.items():
                fixed.enter_context(patch.object(native, name, return_value=result))
            native.verify_inputs({}, stage, prepared, tools, {})
            for name, path, contents in (("configuration", effective, "CONFIG_PRINTK=y\n"),
                                         ("cmake_inputs_sha256", module, "set(mode 2)\n")):
                with self.subTest(name=name):
                    baseline = path.read_text()
                    path.write_text(contents)
                    with self.assertRaisesRegex(ValueError, f"native {name} changed"):
                        native.verify_inputs({}, stage, prepared, tools, {})
                    path.write_text(baseline)
            inputs["toolchain_specs"] = {"specs/nano.specs": "before"}
            with self.assertRaisesRegex(ValueError, "configuration inventory changed.*toolchain_specs"):
                native.verify_inputs({}, stage, prepared, tools, {})
            del inputs["toolchain_specs"]
            native.python_identity.return_value = {"python_distributions": {"sensor": "new bytes"}}
            with self.assertRaisesRegex(ValueError, "native Python dependencies changed"):
                native.verify_inputs({}, stage, prepared, tools, {})

    def test_model_shutdown_failure_invalidates_observations(self):
        handler = ("import signal,sys; signal.signal(signal.SIGTERM, lambda *_: sys.exit(17)); "
                   "print('ready', flush=True); signal.pause()")
        with subprocess.Popen([sys.executable, "-c", handler], stdout=subprocess.PIPE, text=True) as child:
            self.assertEqual(child.stdout.readline().strip(), "ready")
            with self.assertRaisesRegex(RuntimeError, "shutdown: 17"):
                probe = Path(__file__).resolve().parents[2] / "platform/providers/native/esp-idf/tests/qemu_probe.py"
                runpy.run_path(str(probe))["finish_model"](child)

    def test_qemu_lock_includes_the_selected_rom(self):
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            binary = root / "qemu-system-xtensa"
            binary.write_text('#!/bin/sh\nprintf "%s\\n" ' + shlex.quote(str(root)) + '\n')
            binary.chmod(0o755)
            rom = root / "esp32s3_rev0_rom.bin"
            rom.write_bytes(b"model A")
            with patch.dict(os.environ, XPLAT_ESP_QEMU=str(binary)):
                before = esp32s3_qemu.tool_identity({}, os.environ)
                rom.write_bytes(b"model B")
                after = esp32s3_qemu.tool_identity({}, os.environ)
                self.assertEqual(before["qemu"], after["qemu"])
                self.assertNotEqual(before["rom"], after["rom"])
                rom.unlink()
                self.assertNotIn("rom", esp32s3_qemu.tool_identity({}, os.environ))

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

    @unittest.skipUnless(shutil.which("gcc") and shutil.which("objdump"), "native GNU ELF required")
    def test_native_report_identifies_sections_and_scope(self):
        with tempfile.TemporaryDirectory() as tmp:
            image = Path(tmp)
            (image / "program.c").write_text("volatile char buffer[64]; int main(void) { return buffer[0]; }")
            subprocess.run(["gcc", "program.c", "-o", "app.elf"], cwd=image, check=True)
            (image / "app.bin").write_bytes(b"fixture")
            for framework, metric in (("zephyr", "executable_bytes"), ("esp-idf", "application_bytes")):
                cfg = dict(framework=framework, sdk_commit="0" * 40, board="fixture", requires=[])
                usage = native.inspect({"build": {"config": cfg, "files": {}}}, image,
                                       {"objdump": shutil.which("objdump")}, os.environ)
                expected = (image / ("app.elf" if framework == "zephyr" else "app.bin")).stat().st_size
                self.assertEqual(usage[metric], expected)
                bss = next(row for row in usage["sections"] if row["name"] == ".bss")
                self.assertGreaterEqual(bss["size"], 64)
                self.assertEqual(bss["file_payload_bytes"], 0)
                self.assertIn("unresolved", usage["physical_bank_accounting"])
                for field in ("flash_bytes", "static_ram_bytes"):
                    self.assertNotIn(field, usage)
                    with self.assertRaisesRegex(ValueError, f"cannot measure required budget {field}"):
                        check_budget({"budget": {field: 1000000}}, usage)
                self.assertIsNone(usage["stack_peak_bytes"])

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

    def test_project_compiler_arguments_preserve_options_and_relocation(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            compiler = root / "tools/bin/gcc"
            tools = {"sdk": root / "sdk", "cc": compiler}
            plan = {"sources": ["project/app.c"]}

            def configured(folder, option):
                stage = root / folder
                build = stage / "native-build"
                build.mkdir(parents=True, exist_ok=True)
                source = stage / plan["sources"][0]
                row = dict(directory=str(build), file=str(source), output="obj.o",
                           arguments=[str(compiler), option, f"-ffile-prefix-map={stage}=/XPLAT",
                                      "-c", str(source), "-o", "obj.o"])
                (build / "compile_commands.json").write_text(json.dumps([row]))
                return native.configured_units(plan, stage, tools, build)

            initial = configured("first", "-DGAIN=17")
            self.assertEqual(initial, configured("relocated", "-DGAIN=17"))
            self.assertNotEqual(initial, configured("relocated", "-DGAIN=23"))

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
