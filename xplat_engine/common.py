"""Portable byte encodings and deterministic environment for Host tools."""
from contextlib import contextmanager
import fcntl
import hashlib
import json
import os
from pathlib import Path
import tempfile


def require(condition, message):
    if not condition:
        raise ValueError(message)


def encoded(value):
    return (json.dumps(value, indent=2, sort_keys=True, ensure_ascii=False) + "\n").encode()


def sha(data):
    return hashlib.sha256(data).hexdigest()


def file_hash(path):
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def build_env():
    # Ignore implicit make flags, compiler overrides and include paths from the shell.
    # PATH lookups keep their caller-relative meaning when a tool changes to the build stage.
    path = os.pathsep.join(os.path.abspath(entry or os.curdir)
                           for entry in os.environ.get("PATH", os.defpath).split(os.pathsep))
    return {"PATH": path, "LC_ALL": "C",
            "SOURCE_DATE_EPOCH": "315532800"}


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


def revoke_test_outputs(owner, selected, proof_name, lock_name):
    """Revoke testing eligibility even if malformed input prevents selecting a default output."""
    parent = owner.parent / "build"
    if selected is not None:
        outputs = [selected.resolve()]
    elif parent.is_dir():
        outputs = sorted(p for p in parent.iterdir() if p.is_dir() and not p.is_symlink())
    else:
        return
    for out in outputs:
        proof = out / proof_name
        if not proof.is_file() or proof.is_symlink():
            continue
        with file_lock(out / lock_name):
            if selected is not None:
                proof.unlink(missing_ok=True)
            else:
                try:
                    matches = json.loads(proof.read_bytes()).get("owner") == str(owner.resolve())
                except (OSError, ValueError, AttributeError):
                    matches = False
                if matches:
                    proof.unlink()
