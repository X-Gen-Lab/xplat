"""Install the Host Engine with the SDK files selected by the release inventory."""
from pathlib import Path

from setuptools import setup
from setuptools.command.build_py import build_py
from setuptools.command.sdist import sdist

from xplat_dist import BUILD_FILES, INVENTORY, members


class BuildPlatform(build_py):
    def run(self):
        super().run()
        root = Path.cwd()
        dest = Path(self.build_lib) / "xplat_engine/_platform"
        for name in [*members(root), INVENTORY, "distribution/README.md"]:
            if name.startswith("xplat_engine/"):
                continue
            target = dest / name
            target.parent.mkdir(parents=True, exist_ok=True)
            self.copy_file(str(root / name), str(target))


class SourceDistribution(sdist):
    def make_release_tree(self, base_dir, files):
        # The sdist carries the same inputs, in checkout layout, and the build
        # metadata needed to reproduce the wheel with Git unavailable.
        super().make_release_tree(base_dir, [*BUILD_FILES, *members(Path.cwd())])


setup(cmdclass={"build_py": BuildPlatform, "sdist": SourceDistribution})
