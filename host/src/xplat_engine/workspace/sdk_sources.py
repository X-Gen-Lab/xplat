"""Acquire pinned source archives and publish only the selected SDK input closure."""
import os
from pathlib import Path, PurePosixPath
import shutil
import subprocess
import tarfile
import tempfile

from xplat_engine.infrastructure.files import encoded, file_hash, file_lock, publish, require
from xplat_engine.model.native_sdk import registration, registry_root, source_identity


def _archive(cache, package, offline, repair):
    digest = package["sha256"]
    archive = cache / (digest + ".tar.gz")
    with file_lock(cache / ("." + digest + ".lock")):
        if os.path.lexists(archive):
            require(archive.is_file() and not archive.is_symlink(), f"invalid SDK cache file: {archive}")
            if file_hash(archive) == digest:
                return archive
            require(repair and not offline, f"changed SDK cache file: {archive}. Use sdk install --repair online")
        require(not offline, f"missing offline SDK input: {archive}")
        with tempfile.TemporaryDirectory(dir=cache) as work:
            draft = Path(work) / "source.tar.gz"
            subprocess.run(["curl", "-fsSL", "--retry", "3", "--proto", "=https", "--proto-redir", "=https",
                            "--max-time", "600", package["source"], "-o", draft], check=True)
            require(file_hash(draft) == digest, f"download digest mismatch for {package['source']}")
            draft.replace(archive)
    return archive


def _unpack(archive, package, folder):
    """Write regular files only, never restoring owner, links or permissions from a tarball."""
    selected = [PurePosixPath(p) for p in [*package["paths"], package["license"]["file"]]]
    prefix = None
    try:
        with tarfile.open(archive, "r:gz") as source:
            for entry in source:
                member = PurePosixPath(entry.name)
                require(member.parts and not member.is_absolute() and ".." not in member.parts and
                        "\\" not in entry.name and ":" not in entry.name, f"invalid SDK member {entry.name}")
                prefix = prefix or member.parts[0]
                require(member.parts[0] == prefix, f"multiple roots in SDK archive: {archive}")
                if entry.isdir():
                    continue
                path = member.relative_to(prefix)
                if not any(path.is_relative_to(part) for part in selected):
                    continue
                require(entry.isfile(), f"expected a regular SDK file: {entry.name}")
                dest = folder / path
                dest.parent.mkdir(parents=True, exist_ok=True)
                with source.extractfile(entry) as data, dest.open("xb") as output:
                    shutil.copyfileobj(data, output)
    except (EOFError, tarfile.TarError) as error:
        raise ValueError(f"invalid SDK archive {archive}: {error}") from error


def cache_sources(release, cache, *, offline, repair):
    """Share the same package closure across XPlat-owned and native-owned SDKs."""
    cache = cache.resolve() if cache else registry_root() / "cache"
    require(not offline or cache.is_dir(), f"missing offline SDK cache: {cache}")
    cache.mkdir(parents=True, exist_ok=True)
    return {key: _archive(cache, package, offline, repair) for key, package in release["components"].items()}


def prepare_sources(release, root, cache, *, offline, repair):
    for key, archive in cache_sources(release, cache, offline=offline, repair=repair).items():
        _unpack(archive, release["components"][key], root / key)


def install_sources(name, release, cache=None, *, offline=False, repair=False):
    """Commit the registration last. A failed repair must not replace a working installation."""
    home = registry_root()
    home.mkdir(parents=True, exist_ok=True)
    dest = home / (name + ".json")
    with file_lock(home / ("." + name + ".lock")):
        require(not os.path.lexists(dest) or repair, f"{name} is already installed. Use sdk verify or sdk install --repair")
        root = Path(tempfile.mkdtemp(prefix=name + "-", dir=home))
        document = None
        try:
            prepare_sources(release, root, cache, offline=offline, repair=repair)
            document = registration(root, source_identity(name, release, root))
            publish(dest, encoded(document))
        except BaseException:
            if document is None or not dest.is_file() or dest.read_bytes() != encoded(document):
                shutil.rmtree(root)
            raise
    return {"name": name, "root": str(root), "sha256": document["sha256"]}
