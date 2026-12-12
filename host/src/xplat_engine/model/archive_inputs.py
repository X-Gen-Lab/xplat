"""Resolve explicit members of a pinned source archive into static compiler inputs."""
import hashlib
import io
import os
from pathlib import PurePosixPath
import re
import tarfile


def _require(condition, message):
    if not condition:
        raise ValueError(message)


def _path(name):
    _require(isinstance(name, str) and name and all(p not in ("", ".", "..") for p in name.split("/"))
             and not any(c in name for c in ("\\", ":")) and all(ord(c) >= 32 for c in name),
             f"invalid source archive member path: {name!r}")
    return name


def read_members(raw, prefix, requested):
    wanted = {prefix + "/" + name: name for name in requested}
    found = {}
    seen = set()
    total = 0
    try:
        with tarfile.open(fileobj=io.BytesIO(raw), mode="r|*") as bundle:
            for item in bundle:
                name = _path(item.name)
                _require(name not in seen, f"duplicate archive member {name}")
                seen.add(name)
                total += item.size
                _require(len(seen) <= 65536 and total <= 256 * 1024 * 1024, "source archive exceeds limit")
                if name in wanted:
                    _require(item.isfile() and not item.issparse() and item.size <= 16 * 1024 * 1024,
                             f"expected bounded regular archive member {name}")
                    content = bundle.extractfile(item)
                    _require(content is not None, f"missing archive member {name}")
                    found[wanted[name]] = content.read()
    except (tarfile.TarError, EOFError, OSError) as error:
        raise ValueError(f"cannot read source archive: {error}") from error
    missing = set(requested) - found.keys()
    _require(not missing, f"missing archive members: {sorted(missing)}")
    return found


def resolve_archives(entries, target_origin, target_directory, inputs):
    """Record selected archive bytes and member identities without touching the checkout."""
    _require(isinstance(entries, list), "archives must be a list")
    result = {"sources": [], "headers": [], "archives": []}
    identities = set()
    for entry in entries:
        fields = {"id", "file", "sha256", "prefix", "sources", "headers"}
        _require(isinstance(entry, dict) and set(entry) == fields, "invalid source archive fields")
        ident = entry["id"]
        _require(isinstance(ident, str) and re.fullmatch(r"[a-z][a-z0-9.-]*", ident)
                 and ident not in identities, f"invalid or duplicate archive id {ident!r}")
        identities.add(ident)
        prefix = _path(entry["prefix"])
        ref = entry["file"]
        _require(isinstance(ref, str), "archive file must be a path")
        _, key, path = inputs.reference(ref, target_origin, target_directory, ident)
        _require(path.stat().st_size <= 64 * 1024 * 1024, f"{ident}: archive exceeds input limit")
        raw = inputs.record(key, path)
        digest = hashlib.sha256(raw).hexdigest()
        _require(digest == entry["sha256"], f"{ident}: source archive digest mismatch")
        selected = []
        for kind, suffix in (("sources", ".c"), ("headers", ".h")):
            names = entry[kind]
            _require(isinstance(names, list), f"{ident}: {kind} must be a list")
            for name in names:
                name = _path(name)
                _require(name.endswith(suffix) and name not in selected, f"{ident}: invalid or repeated {kind} {name}")
                selected.append(name)
                result[kind].append(f"archive/{ident}/{name}")
        members = read_members(raw, prefix, selected)
        result["archives"].append({"id": ident, "file": key, "prefix": prefix, "sha256": digest,
                                   "members": {k: hashlib.sha256(v).hexdigest() for k, v in sorted(members.items())}})
    return result


def archive_files(plan):
    return [entry["file"] for entry in plan.get("archives", [])]


def stage_archives(plan, stage):
    """Materialize the already-resolved entries using only staged input bytes."""
    epoch = 315532800  # Same normalized 1980-01-01 UTC epoch as the compiler snapshot.
    for entry in plan.get("archives", []):
        key = _path(entry["file"])
        _require(key.split("/")[0] in ("project", "platform"), f"invalid archive key {key}")
        ident = entry["id"]
        _require(isinstance(ident, str) and re.fullmatch(r"[a-z][a-z0-9.-]*", ident),
                 f"invalid archive id {ident!r}")
        raw = (stage / key).read_bytes()
        _require(hashlib.sha256(raw).hexdigest() == entry["sha256"], f"{ident}: staged archive digest mismatch")
        members = read_members(raw, _path(entry["prefix"]), [_path(name) for name in entry["members"]])
        for name, data in members.items():
            _require(hashlib.sha256(data).hexdigest() == entry["members"][name],
                     f"{ident}: archive member digest mismatch: {name}")
            dest = stage / "archive" / ident / PurePosixPath(name)
            dest.parent.mkdir(parents=True, exist_ok=True)
            with dest.open("xb") as output:
                output.write(data)
            os.utime(dest, (epoch, epoch))
