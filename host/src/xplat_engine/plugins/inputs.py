"""Bind imports performed by an installed plugin to its recorded wheel files."""
import builtins
from importlib.machinery import EXTENSION_SUFFIXES, PathFinder, SourceFileLoader
from importlib.util import resolve_name, spec_from_file_location
from pathlib import Path
import sys
from urllib.parse import parse_qsl, unquote, urlsplit, urlunsplit

from xplat_engine.infrastructure.files import file_hash, require, sha
from xplat_engine.plugins.actions import active_plugin_modules


def direct_origin_matches(reference, origin):
    """Compare a PEP 508 direct reference to the separate fields installed under PEP 610."""
    resource, _, fragment = reference.partition("#")
    vcs = origin.get("vcs_info", {})
    if vcs:
        prefix = vcs.get("vcs", "") + "+"
        if not resource.startswith(prefix):
            return False
        location = urlsplit(resource[len(prefix):])
        path, separator, revision = location.path.rpartition("@")
        if separator:
            if unquote(revision) not in (vcs.get("requested_revision"), vcs.get("commit_id")):
                return False
            location = location._replace(path=path)
        resource = urlunsplit(location)
    if resource != origin.get("url"):
        return False
    archive = origin.get("archive_info", {})
    hashes = dict(archive.get("hashes", {}))
    if "hash" in archive:
        algorithm, _, value = archive["hash"].partition("=")
        hashes.setdefault(algorithm, value)
    subdirectory = None
    for name, value in parse_qsl(fragment, keep_blank_values=True):
        if name == "subdirectory":
            subdirectory = value
        elif name not in hashes or hashes[name].lower() != value.lower():
            return False
    return subdirectory == origin.get("subdirectory")


def module_name(member):
    name = member.name
    for suffix in (".py", *EXTENSION_SUFFIXES):
        if name.endswith(suffix):
            parts = [*member.parts[:-1], name[:-len(suffix)]]
            if parts[-1] == "__init__":
                parts.pop()
            if parts and all(part.isidentifier() for part in parts):
                return ".".join(parts)
    return None


def require_declared_import(name):
    modules = active_plugin_modules()
    if modules is None:
        return
    root = name.partition(".")[0]
    require(root == "xplat_engine" or root in sys.stdlib_module_names or
            name in modules or any(module.startswith(name + ".") for module in modules),
            f"undeclared plugin Python dependency: {name}")


def import_locked(name, globals=None, locals=None, fromlist=(), level=0):
    # Ordinary imports can reuse sys.modules without invoking a meta path finder.
    fullname = resolve_name("." * level + name, globals["__package__"]) if level else name
    require_declared_import(fullname)
    return builtins.__import__(name, globals, locals, fromlist, level)


class WheelSourceLoader(SourceFileLoader):
    def __init__(self, name, path, digest):
        super().__init__(name, str(path))
        self.digest = digest

    def exec_module(self, module):
        module.__dict__["__builtins__"] = dict(vars(builtins), __import__=import_locked)
        super().exec_module(module)

    def get_code(self, fullname):
        # A timestamp cache can match the source size and mtime after a wheel
        # update while containing an older program. Compile exactly the bytes verified here.
        source = self.get_data(self.path)
        require(sha(source) == self.digest, f"plugin source changed during import: {fullname}")
        return self.source_to_code(source, self.path)


class WheelImports:
    def __init__(self):
        self.members = {}

    def bind(self, members, entry):
        require(entry in members, f"plugin entry module {entry} is absent from the installed wheel closure")
        for name, (path, digest) in members.items():
            loaded = sys.modules.get(name)
            if loaded is not None:
                origin = getattr(getattr(loaded, "__spec__", None), "origin", None)
                require(origin and Path(origin).resolve() == path, f"plugin import path mismatch: {name}")
                if name in self.members:
                    require(self.members[name] == (path, digest), f"plugin module changed in this process: {name}")
            self.members[name] = (path, digest)
        if self not in sys.meta_path:
            sys.meta_path.insert(0, self)

    def find_spec(self, fullname, path=None, target=None):
        require_declared_import(fullname)
        if fullname not in self.members:
            return None
        expected, digest = self.members[fullname]
        actual = PathFinder.find_spec(fullname, path)
        require(actual and actual.origin and Path(actual.origin).resolve() == expected,
                f"plugin import path mismatch: {fullname}")
        if expected.suffix == ".py":
            loader = WheelSourceLoader(fullname, expected, digest)
            return spec_from_file_location(fullname, expected, loader=loader,
                                           submodule_search_locations=actual.submodule_search_locations)
        require(file_hash(expected) == digest, f"plugin extension changed during import: {fullname}")
        return actual


wheel_imports = WheelImports()
