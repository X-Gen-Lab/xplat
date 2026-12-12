"""Read strict product manifests and track their portable, content-addressed inputs."""
import hashlib
import json
import math
from pathlib import Path
import re


class ProjectError(ValueError):
    """An invalid declaration or an unsatisfied project requirement."""


def unique_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ProjectError(f"duplicate JSON key: {key}")
        result[key] = value
    return result


def fields(value, required, owner, optional=()):
    if not isinstance(value, dict):
        raise ProjectError(f"{owner}: expected an object")
    missing = set(required) - value.keys()
    extra = value.keys() - set(required) - set(optional)
    if missing or extra:
        raise ProjectError(f"{owner} fields: missing {sorted(missing)}, unknown {sorted(extra)}")


def strings(value, owner):
    if not isinstance(value, list) or not all(isinstance(item, str) and item for item in value):
        raise ProjectError(f"{owner}: expected a list of nonempty strings")
    if len(value) != len(set(value)):
        raise ProjectError(f"{owner}: duplicate name")
    return set(value)


def contract_major(major, owner):
    if type(major) is not int or major < 1:
        raise ProjectError(f"{owner}: expected a positive contract major")


def release_version(version, owner):
    number = r"(0|[1-9][0-9]*)"
    if not isinstance(version, str) or not re.fullmatch(rf"{number}\.{number}\.{number}", version):
        raise ProjectError(f"{owner}: expected a stable major.minor.patch version")


def _invalid_number(value):
    raise ProjectError(f"non-finite number {value} is not a manifest value")


def _finite_float(value):
    parsed = float(value)
    if not math.isfinite(parsed):
        _invalid_number(value)
    return parsed


def _parse_document(raw, suffix, owner):
    try:
        if suffix == ".json":
            return json.loads(raw, object_pairs_hook=unique_keys, parse_constant=_invalid_number,
                              parse_float=_finite_float)
        if suffix not in (".yaml", ".yml"):
            raise ProjectError("expected a .json, .yaml or .yml document")
        try:
            import yaml
        except ImportError as error:
            raise ProjectError("reading YAML requires PyYAML (or use JSON)") from error

        class Loader(yaml.SafeLoader):
            def construct_mapping(self, node, deep=False):
                if not isinstance(node, yaml.MappingNode):
                    raise ProjectError("expected a YAML mapping")
                self.flatten_mapping(node)
                result = {}
                for key, value in self.construct_pairs(node, deep=deep):
                    if not isinstance(key, str):
                        raise ProjectError("YAML object keys must be strings")
                    if key in result:
                        raise ProjectError(f"duplicate YAML key: {key}")
                    result[key] = value
                return result

        try:
            value = yaml.load(raw, Loader=Loader)
            # JSON and YAML share the same finite data model in the IR and lock.
            try:
                json.dumps(value, allow_nan=False)
            except (TypeError, ValueError) as error:
                raise ProjectError(f"expected JSON-compatible YAML values: {error}") from error
            return value
        except yaml.YAMLError as error:
            raise ProjectError(str(error)) from error
    except (ValueError, UnicodeError) as error:
        raise ProjectError(f"{owner}: {error}") from error


def read_document(path, *, format_suffix=None):
    """Read a JSON or optional safe YAML manifest, rejecting duplicate keys."""
    path = Path(path)
    return _parse_document(path.read_bytes(), format_suffix or path.suffix.lower(), path)


def read_object(path):
    """Read a manifest whose root must be a mapping."""
    data = read_document(path)
    if not isinstance(data, dict):
        raise ProjectError(f"{path}: expected an object")
    return data


def schema(document, expected, version, owner, optional=()):
    fields(document, expected, owner, optional)
    if type(document["schema"]) is not int or document["schema"] != version:
        raise ProjectError(f"{owner}: expected schema {version}")


def identifier(name, owner):
    if not isinstance(name, str) or not re.fullmatch(r"[a-z][a-z0-9]*(?:[._-][a-z0-9]+)*", name):
        raise ProjectError(f"{owner}: invalid identifier {name!r}")


def identifiers(names, owner):
    for name in strings(names, owner):
        identifier(name, owner)


def contracts(value, owner):
    if not isinstance(value, dict):
        raise ProjectError(f"{owner}: expected a capability to contract-major mapping")
    for capability, major in value.items():
        identifier(capability, owner)
        contract_major(major, f"{owner} {capability}")


class Inputs:
    def __init__(self, project_root, platform_root):
        self.roots = {"project": project_root, "platform": platform_root}
        self.paths = {}
        self.digests = {}

    def reference(self, name, origin, directory, owner, *, directory_ref=False):
        if isinstance(name, str) and name.startswith("@xplat/"):
            name = name[len("@xplat/"):]
            origin, directory = "platform", self.roots["platform"]
        key, path = self.locate(origin, directory, name, owner, directory_ref=directory_ref)
        return origin, key, path

    def locate(self, origin, directory, name, owner, *, directory_ref=False):
        if (not isinstance(name, str) or not name or name.startswith("/") or "\\" in name
                or ":" in name or any(ord(c) < 32 for c in name)):
            raise ProjectError(f"{owner}: expected a portable relative file path, got {name!r}")
        root = self.roots[origin]
        try:
            path = (directory / name).resolve()
            relative = path.relative_to(root)
        except (RuntimeError, ValueError, OSError) as error:
            raise ProjectError(f"{owner}: {name!r} escapes or cannot be resolved in {origin}") from error
        if directory_ref:
            if not path.is_dir():
                raise ProjectError(f"{owner}: missing include directory {name!r} in {origin}")
        elif not path.is_file():
            raise ProjectError(f"{owner}: missing regular file {name!r} in {origin}")
        return f"{origin}/{relative.as_posix()}", path

    def record(self, key, path):
        raw = path.read_bytes()
        digest = hashlib.sha256(raw).hexdigest()
        if self.digests.setdefault(key, digest) != digest:
            raise ProjectError(f"input changed while resolving: {key}")
        self.paths[key] = path
        return raw

    def document(self, key, path):
        return _parse_document(self.record(key, path), path.suffix.lower(), key)
