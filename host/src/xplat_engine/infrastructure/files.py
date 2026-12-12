"""Portable encodings, content hashes and atomic filesystem operations."""
from contextlib import contextmanager
import fcntl
import hashlib
import json
import os
from pathlib import Path
import tempfile


def shipped_root():
    package = Path(__file__).resolve().parents[1]
    bundled = package / "_platform"
    return package.parents[2] if package.parent.name == "src" and not bundled.is_dir() else bundled


def require(condition, message):
    if not condition:
        raise ValueError(message)


def encoded(value):
    return (json.dumps(value, indent=2, sort_keys=True, ensure_ascii=False, allow_nan=False) + "\n").encode()


def sha(data):
    return hashlib.sha256(data).hexdigest()


def file_hash(path):
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def publish(path, data):
    # Stage on the same filesystem for atomic replacement.
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as pending:
        temporary = Path(pending.name)
        try:
            pending.write(data)
            pending.flush()
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)


@contextmanager
def file_lock(path, *, shared=False):
    with path.open("r" if shared else "a") as gate:
        fcntl.flock(gate, fcntl.LOCK_SH if shared else fcntl.LOCK_EX)
        yield


def inventory(directory):
    return {p.name: file_hash(p) for p in sorted(directory.iterdir())}
