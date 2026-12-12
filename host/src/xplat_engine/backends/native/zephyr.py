"""Delegate the frozen application to the native Zephyr simulator project."""
import os

from xplat_engine.backends.native.contract import cmake_string


def write_project(plan, stage, tools, args):
    project = stage / "native-project"
    config = plan["build"]["config"]
    source_dir = project
    source_list = " ".join(cmake_string(os.path.relpath(stage / key, source_dir)) for key in plan["sources"])
    include_list = " ".join(cmake_string(os.path.relpath(stage / key, source_dir)) for key in plan["include_dirs"])
    conf = plan["build"]["files"].get("kconfig")
    stage_map = cmake_string(f"-ffile-prefix-map={stage}=/XPLAT")
    # The simulator's final process is built by a separate Make invocation.
    # Apply the prefix mapping to both Zephyr's kernel and its native runner.
    sdk_map = cmake_string("-ffile-prefix-map=" + str(tools["sdk"]) + "=/ZEPHYR")
    prefix_maps = f"{stage_map} {sdk_map}"
    top = ('find_package(Zephyr REQUIRED HINTS "$ENV{ZEPHYR_BASE}")\nproject(xplat_native)\n'
           f'zephyr_compile_options({prefix_maps})\n'
           f'target_compile_options(native_simulator INTERFACE {prefix_maps})\n'
           f'target_sources(app PRIVATE {source_list})\ntarget_include_directories(app PRIVATE {include_list})\n')
    args.extend(["-DBOARD=" + config["board"], "-DPython3_EXECUTABLE=" + str(tools["python"]),
                 "-DBUILD_VERSION=" + config["sdk_commit"][:12], "-DUSER_CACHE_DIR=" + str(stage / "zephyr-cache"),
                 "-DZEPHYR_MODULES=", "-DZEPHYR_EXTRA_MODULES="])
    (project / "prj.conf").write_bytes((stage / conf).read_bytes() if conf else b"")
    (project / "CMakeLists.txt").write_text("cmake_minimum_required(VERSION 3.20)\n" + top)
