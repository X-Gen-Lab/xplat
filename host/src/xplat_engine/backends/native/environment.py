"""Identify the checked-out SDK and Python environment used by native builds."""
from importlib import metadata
import json
import os
from pathlib import Path
import subprocess

from xplat_engine.infrastructure.files import encoded, file_hash, require, sha
from xplat_engine.infrastructure.toolchain import build_env, run_text
from xplat_engine.plugins.identity import distribution_identity


def sdk_identity(sdk, commit, env=None):
    if env is None:
        env = build_env()

    def git(*args):
        return run_text(["git", "-C", sdk, *args], env)
    head = git("rev-parse", "HEAD")
    require(head == commit, f"native SDK commit {head} differs from declared {commit}")
    require(not git("status", "--porcelain", "--untracked-files=normal", "--ignore-submodules=none"),
            f"dirty native SDK {sdk}")
    # Gitlinks in the parent tree declare every nested revision. Uninitialised
    # submodules outside the configured subset are harmless and recorded.
    refs = git("submodule", "status", "--recursive")
    require(not any(line.startswith(("+", "U")) for line in refs.splitlines()), "native SDK gitlink mismatch")
    return {"commit": head, "gitlinks": sorted(line.lstrip().split(" (", 1)[0] for line in refs.splitlines())}


def python_layout(python, env):
    # Inspect the interpreter that CMake invokes; the CLI can live in a different environment.
    script = ("import json,sys,sysconfig; print(json.dumps([sys.path, "
              "sysconfig.get_config_var('LIBDIR'), sysconfig.get_config_var('LDLIBRARY')]))")
    return json.loads(subprocess.check_output([python, "-I", "-B", "-c", script], env=env))


def python_identity(python, env):
    paths, libdir, library = python_layout(python, env)
    packages = sorted((distribution_identity(dist) for dist in metadata.distributions(path=paths)),
                      key=lambda item: (item["distribution"], item["version"], item["sha256"]))
    record = {"python_packages_sha256": sha(encoded([(pkg["distribution"], pkg["version"]) for pkg in packages])),
              "python_distributions": packages}
    if libdir and library and (Path(libdir) / library).is_file():
        record["python_library_sha256"] = file_hash(Path(libdir) / library)
    return record


def native_env(config, stage, tools, env):
    result = dict(env, HOME=str(stage / "home"), PYTHONDONTWRITEBYTECODE="1",
                  PYTHONPYCACHEPREFIX=str(stage / "pycache"), PIP_NO_INDEX="1", GIT_ALLOW_PROTOCOL="")
    (stage / "home").mkdir(exist_ok=True)
    if config["framework"] == "esp-idf":
        result.update(IDF_PATH=str(tools["sdk"]), IDF_COMPONENT_MANAGER="0", IDF_TARGET=config["board"],
                      IDF_PYTHON_ENV_PATH=str(tools["python"].parent.parent))
        result["IDF_TOOLS_PATH"] = str(tools["idf_tools_path"])
        if "rom_elfs" in tools:
            # gen_gdbinit.py concatenates the ROM filename directly, as specified by tools.json.
            result["ESP_ROM_ELF_DIR"] = str(tools["rom_elfs"]) + os.sep
    else:
        result.update(ZEPHYR_BASE=str(tools["sdk"]), ZEPHYR_TOOLCHAIN_VARIANT="host")
        if "zephyr_board" in tools:
            result.update(ZEPHYR_TOOLCHAIN_VARIANT="cross-compile",
                          CROSS_COMPILE=str(tools["cc"]).removesuffix("gcc"))
    return result
