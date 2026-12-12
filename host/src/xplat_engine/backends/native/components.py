"""Translate resolved sources to ESP-IDF CMake project inputs."""
import os

from xplat_engine.backends.native.contract import cmake_string


def write_project(plan, stage, tools, args):
    project = stage / "native-project"
    config = plan["build"]["config"]
    source_dir = project / "main"
    source_dir.mkdir(exist_ok=True)
    source_list = " ".join(cmake_string(os.path.relpath(stage / key, source_dir)) for key in plan["sources"])
    include_list = " ".join(cmake_string(os.path.relpath(stage / key, source_dir)) for key in plan["include_dirs"])
    conf = plan["build"]["files"].get("kconfig")
    stage_map = cmake_string(f"-ffile-prefix-map={stage}=/XPLAT")
    top = ('set(COMPONENTS main)\ninclude("$ENV{IDF_PATH}/tools/cmake/project.cmake")\nproject(xplat_native)\n')
    args.extend(["-DCCACHE_ENABLE=0", "-DIDF_TARGET=" + config["board"], "-DPYTHON=" + str(tools["python"]),
                 "-DPROJECT_VER=" + plan["packages"][plan["application"]]["version"]])
    if conf:
        args.append("-DSDKCONFIG_DEFAULTS=" + str(stage / conf))
    requires = " ".join(config["requires"])
    (source_dir / "CMakeLists.txt").write_text(
        f"idf_component_register(SRCS {source_list} INCLUDE_DIRS {include_list} PRIV_REQUIRES {requires})\n"
        f"target_compile_options(${{COMPONENT_LIB}} PRIVATE {stage_map})\n")
    (project / "CMakeLists.txt").write_text("cmake_minimum_required(VERSION 3.20)\n" + top)
