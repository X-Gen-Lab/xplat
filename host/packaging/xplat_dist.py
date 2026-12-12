"""PEP 517 backend for building distributions from XPlat's reviewed file list."""
import argparse
from contextlib import contextmanager
import os
from pathlib import Path, PurePosixPath
import shutil
import subprocess
import tempfile


INVENTORY = "host/packaging/files.txt"
WHEEL_METADATA_INPUTS = ("VERSION", INVENTORY, "host/packaging/README.md", "host/packaging/sdk-README.md")
BUILD_FILES = ("pyproject.toml", "setup.py", "README.md", "xplat.py", "host/packaging/xplat_dist.py", *WHEEL_METADATA_INPUTS)
SOURCE_ROOTS = (
    "host/src/xplat_engine", "platform", "licenses", "products/stm32-robot-controller", "products/robot-lab", "products/esp-robot-gateway",
    "examples/stm32", "examples/8051", "examples/communication", "examples/composition",
    "examples/ecosystem", "examples/getting-started",
    "examples/hardware/dual-uart", "examples/hardware/pin-output",
    "examples/native/esp-family", "examples/native/managed-qr", "examples/native/managed-touch", "examples/native/esp-runtime",
    "examples/native/esp-devices", "examples/native/esp-p4-capture", "examples/native/esp32s3-ota",
    "examples/native/cube-project", "examples/native/zephyr-stm32", "examples/native/zephyr", "examples/native/esp32s3", "examples/riscv", "examples/stream-transfer",
    "tests/vectors/link-v1.json",
)
SOURCE_ONLY = {
    "platform/dependencies/cache/g474boot-sources.tar.gz",
}


def wheel_path(source):
    if source.startswith("host/src/xplat_engine/"):
        return source.removeprefix("host/src/")
    return "xplat_engine/_platform/" + source



def members(root):
    names = (root / INVENTORY).read_text(encoding="utf-8").splitlines()
    if not names or names != sorted(set(names)):
        raise ValueError(f"{INVENTORY} must contain sorted, unique source paths")
    for name in names:
        path = PurePosixPath(name)
        if not path.parts or path.as_posix() != name or path.is_absolute() or ".." in path.parts or "\\" in name or ":" in name:
            raise ValueError(f"invalid distribution path: {name!r}")
    return names


def tracked(root):
    listed = subprocess.check_output(["git", "ls-files", "-z", "--", *SOURCE_ROOTS], cwd=root).decode().split("\0")
    return sorted(name for name in listed if name and name not in SOURCE_ONLY)


@contextmanager
def release_tree():
    # A reused build/lib, restored vendor cache or stale egg-info can otherwise
    # leak files into a wheel, even when the source data copy itself is exact.
    root = Path.cwd().resolve()
    with tempfile.TemporaryDirectory(prefix="xplat-dist-") as tmp:
        tree = Path(tmp)
        for name in (*BUILD_FILES, *members(root)):
            source = root / name
            if not source.is_file() or source.resolve() != source:
                raise ValueError(f"missing or symbolic distribution input: {name}")
            target = tree / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, target)
            target.chmod(0o755 if source.stat().st_mode & 0o111 else 0o644)
        os.chdir(tree)
        try:
            yield
        finally:
            os.chdir(root)


def _build(method, output, settings, metadata=None):
    from setuptools import build_meta
    output = str(Path(output).resolve())
    args = [output, settings]
    if metadata is not None:
        args.append(str(Path(metadata).resolve()))
    # setuptools records filesystem permissions in wheel ZIP metadata. PEP 517 calls this
    # backend in a build subprocess. Restore the parent policy for embedded callers.
    previous_umask = os.umask(0o022)
    try:
        with release_tree():
            return getattr(build_meta, method)(*args)
    finally:
        os.umask(previous_umask)


def build_sdist(sdist_directory, config_settings=None):
    return _build("build_sdist", sdist_directory, config_settings)


def build_wheel(wheel_directory, config_settings=None, metadata_directory=None):
    return _build("build_wheel", wheel_directory, config_settings, metadata_directory)


def prepare_metadata_for_build_wheel(metadata_directory, config_settings=None):
    return _build("prepare_metadata_for_build_wheel", metadata_directory, config_settings)


def build_editable(wheel_directory, config_settings=None, metadata_directory=None):
    # An editable install intentionally refers to the developer's checkout.
    from setuptools import build_meta
    return build_meta.build_editable(wheel_directory, config_settings, metadata_directory)


if __name__ == "__main__":
    cmd = argparse.ArgumentParser(description="Maintain the tracked XPlat distribution file list.")
    cmd.add_argument("--update", action="store_true", help="write the list from the Git index")
    args = cmd.parse_args()
    root = Path(__file__).resolve().parents[2]
    names = tracked(root)
    if args.update:
        (root / INVENTORY).write_text("".join(name + "\n" for name in names), encoding="utf-8")
    elif names != members(root):
        diff = sorted(set(names).symmetric_difference(members(root)))
        cmd.exit(1, "distribution file list differs from the Git index:\n" + "\n".join(diff) + "\n")
