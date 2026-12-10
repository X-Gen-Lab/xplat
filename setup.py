"""Assemble tracked SDK inputs at their original relative paths in the wheel."""
from pathlib import Path
import shutil
import subprocess

from setuptools import setup
from setuptools.command.build_py import build_py


SDK_INPUTS = (
    "xplat.py", "components", "contracts", "evidence/esp32s3/tools.json", "examples", "fleet", "hardware", "licenses", "packages",
    "planning", "ports", "profiles", "providers", "runtime", "schemas", "sdk", "simulation", "tests/vectors", "tools",
)


class BuildPlatform(build_py):
    def run(self):
        super().run()
        root = Path(__file__).resolve().parent
        if (root / ".git").exists():
            names = subprocess.check_output(["git", "ls-files", "-z", "--", *SDK_INPUTS], cwd=root)
            sources = [root / name for name in names.decode().split("\0") if name]
        else:
            # An unpacked sdist already contains the packaging manifest's files.
            sources = []
            for name in SDK_INPUTS:
                path = root / name
                sources.extend(path.rglob("*") if path.is_dir() else [path])
        dest = Path(self.build_lib) / "xplat_engine/_platform"
        if dest.exists():
            shutil.rmtree(dest)
        for source in sources:
            if source.is_file():
                target = dest / source.relative_to(root)
                target.parent.mkdir(parents=True, exist_ok=True)
                self.copy_file(str(source), str(target))


setup(cmdclass={"build_py": BuildPlatform})
