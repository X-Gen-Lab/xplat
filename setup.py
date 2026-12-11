"""Install the Host Engine with the SDK files selected by the release inventory."""
import gzip
import os
import re
import shutil
from pathlib import Path
import tarfile
import tempfile

from setuptools import setup
from setuptools.command.build_py import build_py
from setuptools.command.sdist import sdist

from host.packaging.xplat_dist import BUILD_FILES, WHEEL_METADATA_INPUTS, members


class BuildPlatform(build_py):
    def run(self):
        super().run()
        root = Path.cwd()
        dest = Path(self.build_lib) / "host/src/xplat_engine/_platform"
        for name in [*members(root), *WHEEL_METADATA_INPUTS]:
            if name.startswith("host/src/xplat_engine/"):
                continue
            target = dest / name
            target.parent.mkdir(parents=True, exist_ok=True)
            self.copy_file(str(root / name), str(target))


class SourceDistribution(sdist):
    def make_release_tree(self, base_dir, files):
        # The sdist carries the same inputs, in checkout layout, and the build
        # metadata needed to reproduce the wheel with Git unavailable.
        super().make_release_tree(base_dir, [*BUILD_FILES, *members(Path.cwd())])
        # Older egg_info omits Requires-Dist for optional dependencies in PKG-INFO.
        # Generate the same core metadata the wheel publishes for this distribution.
        with tempfile.TemporaryDirectory() as temp:
            info = self.distribution.reinitialize_command("dist_info")
            info.output_dir = temp
            info.ensure_finalized()
            info.run()
            shutil.copyfile(Path(info.dist_info_dir) / "METADATA", Path(base_dir) / "PKG-INFO")

    def make_archive(self, base_name, format, root_dir=None, base_dir=None, owner=None, group=None):
        if format != "gztar":
            return super().make_archive(base_name, format, root_dir, base_dir, owner, group)
        epoch = int(os.environ.get("SOURCE_DATE_EPOCH", "315532800"))
        if not 0 <= epoch < 2**32:
            raise ValueError("SOURCE_DATE_EPOCH is outside the gzip timestamp range")

        def portable(member):
            member.uid = member.gid = 0
            member.uname = member.gname = ""
            member.mtime = epoch
            member.mode = 0o755 if member.isdir() or member.mode & 0o111 else 0o644
            member.pax_headers = {}
            return member

        # Older setuptools passes the hyphenated project name as the staging path.
        # PEP 625 requires the normalized distribution name in the archive and root.
        project = re.sub(r"[-_.]+", "_", self.distribution.get_name()).lower()
        basename = project + "-" + self.distribution.get_version()
        target = Path(base_name).with_name(basename + ".tar.gz")
        target.parent.mkdir(parents=True, exist_ok=True)
        source = Path(root_dir or ".") / base_dir
        with target.open("wb") as stream, gzip.GzipFile(filename="", mode="wb", fileobj=stream, mtime=epoch) as gz:
            with tarfile.open(fileobj=gz, mode="w", format=tarfile.PAX_FORMAT) as archive:
                archive.add(source, arcname=basename, filter=portable)
        return str(target)


setup(cmdclass={"build_py": BuildPlatform, "sdist": SourceDistribution})
