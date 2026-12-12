"""Identify build tools, interpreters and their host shared libraries."""
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess

from xplat_engine.infrastructure.files import file_hash, require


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
        return self.digest_resolved(Path(path).resolve())

    def digest_resolved(self, path):
        """Hash a canonical filename discovered by a directory walk, retaining pre/post stamps."""
        stamp = self.stamp(path)
        if path in self.files:
            previous, digest = self.files[path]
            require(stamp == previous, f"locked tool input changed during build: {path}")
            return digest
        digest = file_hash(path)
        require(stamp == self.stamp(path), f"locked tool input changed while hashing: {path}")
        self.files[path] = (stamp, digest)
        return digest

    def verify(self):
        for path, (stamp, _) in self.files.items():
            require(stamp == self.stamp(path), f"locked tool input changed during build: {path}")

    def executable(self, name):
        found = shutil.which(name, path=self.env["PATH"])
        require(found, f"missing selected executable: {name}")
        return Path(found).resolve()

    def program(self, path):
        path = Path(path).resolve()
        digest = self.digest_resolved(path)
        if path in self.runtime:
            return self.runtime[path]
        with path.open("rb") as handle:
            prefix = handle.read(256)
        libraries = {}
        if prefix.startswith(b"\x7fELF"):
            ldd = shutil.which("ldd", path=os.defpath)
            require(ldd, "ELF host tools requires ldd to identify host shared libraries")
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
            require(words, f"unknown host tool interpreter: {path}")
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
