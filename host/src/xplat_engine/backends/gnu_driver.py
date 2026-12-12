"""Observe the GNU driver's real phase commands and host-side executable inputs."""
import os
from pathlib import Path
import shlex
import subprocess
import sys

from xplat_engine.infrastructure.files import encoded, require, sha


def collect2_linker(argv, lines, work, env, files, execute):
    if execute:
        # The link command passes -v to collect2 so it reports the actual ld.
        reports = [index for index, line in enumerate(lines) if line.startswith("collect2 version ")]
        require(len(reports) == 1 and reports[0] + 1 < len(lines), "GNU collect2 did not report its linker")
        name, separator, _ = lines[reports[0] + 1].partition(" -")
        require(name and separator, "GNU collect2 linker trace is incomplete")
    else:
        # Use the same driver invocation so phase-specific wrapper options such
        # as -B influence the linker probe exactly as they do the link.
        name = subprocess.check_output([*argv, "-print-prog-name=ld"], cwd=work, env=env, text=True).strip()
    if os.path.dirname(name):
        name = work / name
    return files.program(files.executable(name))


def trace_driver(argv, work, env, files, roles, *, execute=False):
    """Record actual child programs, ordered options, search paths and driver-selected files."""
    switches = ["-v"] if execute else ["-v", "-###"]
    proc = subprocess.run([argv[0], *switches, *argv[1:]], cwd=work, env=env, text=True, capture_output=True)
    if proc.returncode:
        sys.stderr.write(proc.stderr)
        proc.check_returncode()
    lines = proc.stderr.splitlines()
    driver = next((line.partition("=")[2] for line in lines if line.startswith("COLLECT_GCC=")), None)
    require(driver, "GNU compiler must report the selected driver")
    driver = files.executable(driver)
    prefix = driver.parent.parent
    options = next((shlex.split(line.partition("=")[2]) for line in lines if line.startswith("COLLECT_GCC_OPTIONS=")), None)
    require(options is not None, "GNU compiler must report effective driver options")
    require(not any(option == "-flto" or option.startswith("-flto=") for option in options),
            "GNU backend does not support link-time optimization")
    require(not any(option.startswith("-fuse-ld=") for option in options),
            "GNU backend does not support alternate linker selection with -fuse-ld")

    def directory(value):
        absolute = Path(value).resolve()
        return "@toolchain/" + absolute.relative_to(prefix).as_posix() if absolute.is_relative_to(prefix) else str(absolute)

    def argument(token, previous):
        if token.startswith("-L/"):
            return "-L" + directory(token[2:])
        if token.startswith("-plugin-opt=/"):
            plugin = Path(token.partition("=")[2])
            return ["-plugin-opt", plugin.name, files.program(plugin)]
        if token.startswith("/") and Path(token).is_file():
            path = Path(token)
            if previous == "-dynamic-linker":
                return token  # The literal target interpreter path is embedded in the ELF.
            if previous == "-plugin":
                return ["-plugin", path.name, files.program(path)]
            return ["file", path.name, files.digest(path)]
        if token.startswith("/") and Path(token).is_dir():
            return directory(token)
        return token

    commands = []
    selected = []
    search = {}
    for line in lines:
        key, _, value = line.partition("=")
        if key in {"COMPILER_PATH", "LIBRARY_PATH"}:
            search[key] = [directory(item) for item in value.split(os.pathsep) if item]
        if not line.startswith(" "):
            continue
        upcoming = roles[len(commands):len(commands) + 1]
        if not upcoming:
            continue
        words = shlex.split(line.strip())
        if not words:
            continue
        role = Path(words[0]).name.split("-")[-1]
        if role not in upcoming[0]:
            continue
        selected.append(role)
        tool = files.executable(words[0])
        options = [argument(token, words[i]) for i, token in enumerate(words[1:])]
        commands.append([files.program(tool), options])
    require(len(commands) == len(roles), f"GNU driver phase trace is incomplete: {selected}")
    record = {"driver": files.program(driver), "search": search, "commands": commands}
    if selected == ["collect2"]:
        record["linker"] = collect2_linker(argv, lines, work, env, files, execute)
    return sha(encoded(record)), proc.stdout
