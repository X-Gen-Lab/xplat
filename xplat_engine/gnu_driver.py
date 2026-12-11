"""Observe the GNU driver's real phase commands and host-side executable inputs."""
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys

from .common import encoded, file_hash, require, sha


class ToolFiles:
    def __init__(self, env):
        self.env = env
        self.files = {}
        self.runtime = {}

    @staticmethod
    def stamp(path):
        info = path.stat()
        return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns

    def digest(self, path):
        path = Path(path).resolve()
        stamp = self.stamp(path)
        if path in self.files:
            previous, digest = self.files[path]
            require(stamp == previous, f"GNU toolchain file changed during build: {path}")
            return digest
        digest = file_hash(path)
        require(stamp == self.stamp(path), f"GNU toolchain file changed while hashing: {path}")
        self.files[path] = (stamp, digest)
        return digest

    def verify(self):
        for path, (stamp, _) in self.files.items():
            require(stamp == self.stamp(path), f"GNU toolchain file changed during build: {path}")

    def executable(self, name):
        found = shutil.which(name, path=self.env["PATH"])
        require(found, f"missing selected GNU executable: {name}")
        return Path(found).resolve()

    def program(self, path):
        path = Path(path).resolve()
        digest = self.digest(path)
        if path in self.runtime:
            return self.runtime[path]
        with path.open("rb") as handle:
            prefix = handle.read(256)
        libraries = {}
        if prefix.startswith(b"\x7fELF"):
            ldd = shutil.which("ldd", path=os.defpath)
            require(ldd, "ELF GNU toolchain requires ldd to identify host shared libraries")
            output = subprocess.run([ldd, path], env=self.env, capture_output=True, text=True)
            listing = output.stdout + output.stderr
            static = "not a dynamic executable" in listing or "statically linked" in listing
            require("not found" not in listing and (not output.returncode or static),
                    f"cannot identify host shared libraries for {path}")
            for line in listing.splitlines():
                match = re.match(r"\s*(?:(\S+) => )?(/.+?)\s+\(0x[0-9a-fA-F]+\)", line)
                if match:
                    library = Path(match[2])
                    libraries[match[1] or library.name] = self.digest(library)
            require(libraries or static, f"empty host shared library trace for {path}")
        elif prefix.startswith(b"#!"):
            words = shlex.split(os.fsdecode(prefix.splitlines()[0][2:]).strip())
            require(words, f"unknown GNU tool interpreter: {path}")
            interpreter = self.executable(words[0])
            libraries["interpreter"] = self.program(interpreter)
            if interpreter.name == "env":
                command = words[2:] if words[1:2] == ["-S"] else words[1:]
                require(command and not command[0].startswith("-"), f"unsupported env interpreter: {path}")
                libraries["command"] = self.program(self.executable(command[0]))
        else:
            raise ValueError(f"cannot identify host executable format: {path}")
        identity = {"sha256": digest, "runtime": libraries}
        self.runtime[path] = identity
        return identity


def trace_driver(argv, work, env, files, roles, execute=False):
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
    return sha(encoded(record)), proc.stdout
