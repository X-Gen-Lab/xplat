"""Resolve a schema 2 application into a relocatable, static C build plan."""
from collections import defaultdict, deque
from dataclasses import dataclass
from graphlib import CycleError, TopologicalSorter
import json
from pathlib import Path
import re

from xplat import ProjectError, contract_major, fields, release_version, sha, strings, unique_keys


TARGETS = ("host", "avr", "g474-bare")
PROFILES = ("nano", "tiny", "standard", "advanced", "host")
PROJECT_FIELDS = {"schema", "name", "target", "profile", "application", "manifests", "providers"}
MODULE_FIELDS = {"schema", "kind", "id", "version", "sources", "headers", "dependencies",
                 "provides", "requires", "uses"}


def _parse_document(raw, suffix, owner):
    try:
        if suffix == ".json":
            return json.loads(raw, object_pairs_hook=unique_keys)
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
            return yaml.load(raw, Loader=Loader)
        except yaml.YAMLError as error:
            raise ProjectError(str(error)) from error
    except (ValueError, UnicodeError) as error:
        raise ProjectError(f"{owner}: {error}") from error


def read_document(path):
    """Read a JSON or optional safe YAML manifest, rejecting duplicate keys."""
    path = Path(path)
    return _parse_document(path.read_bytes(), path.suffix.lower(), path)


def _schema(document, expected, version, owner):
    fields(document, expected, owner)
    if type(document["schema"]) is not int or document["schema"] != version:
        raise ProjectError(f"{owner}: expected schema {version}")


def _identifier(name, owner):
    if not isinstance(name, str) or not re.fullmatch(r"[a-z][a-z0-9]*(?:[._-][a-z0-9]+)*", name):
        raise ProjectError(f"{owner}: invalid identifier {name!r}")


def _identifiers(names, owner):
    for name in strings(names, owner):
        _identifier(name, owner)


def _contracts(value, owner):
    if not isinstance(value, dict):
        raise ProjectError(f"{owner}: expected a capability to contract-major mapping")
    for capability, major in value.items():
        _identifier(capability, owner)
        contract_major(major, f"{owner} {capability}")


class _Inputs:
    def __init__(self, project_root, platform_root):
        self.roots = {"project": project_root, "platform": platform_root}
        self.paths = {}
        self.digests = {}

    def locate(self, origin, directory, name, owner):
        if (not isinstance(name, str) or not name or name.startswith("/") or "\\" in name
                or ":" in name or any(ord(c) < 32 for c in name)):
            raise ProjectError(f"{owner}: expected a portable relative file path, got {name!r}")
        root = self.roots[origin]
        try:
            path = (directory / name).resolve()
            relative = path.relative_to(root)
        except (RuntimeError, ValueError, OSError) as error:
            raise ProjectError(f"{owner}: {name!r} escapes or cannot be resolved in {origin}") from error
        if not path.is_file():
            raise ProjectError(f"{owner}: missing regular file {name!r} in {origin}")
        return f"{origin}/{relative.as_posix()}", path

    def record(self, key, path):
        raw = path.read_bytes()
        self.paths[key] = path
        self.digests[key] = sha(raw)
        return raw

    def document(self, key, path):
        return _parse_document(self.record(key, path), path.suffix.lower(), key)


@dataclass
class _Module:
    origin: str
    key: str
    path: Path
    data: dict


def _catalog(project, inputs):
    catalog = {}
    references = strings(project["manifests"], "project manifests")
    for ref in sorted(references):
        origin = "platform" if ref.startswith("@xplat/") else "project"
        name = ref.removeprefix("@xplat/")
        key, path = inputs.locate(origin, inputs.roots[origin], name, f"project manifest {ref}")
        data = inputs.document(key, path)
        _schema(data, MODULE_FIELDS, 2, key)
        name = data["id"]
        _identifier(name, key)
        owner = f"{key} ({name})"
        if name in catalog:
            raise ProjectError(f"{owner}: duplicate module id already declared by {catalog[name].key}")
        if data["kind"] not in ("component", "provider"):
            raise ProjectError(f"{owner}: expected kind component or provider")
        release_version(data["version"], owner)
        for field in ("sources", "headers"):
            strings(data[field], f"{owner} {field}")
        for field in ("dependencies", "uses"):
            _identifiers(data[field], f"{owner} {field}")
        for field in ("requires", "provides"):
            _contracts(data[field], f"{owner} {field}")
        catalog[name] = _Module(origin, key, path, data)
    return catalog


def _read_profile(inputs, profile):
    key, path = inputs.locate("platform", inputs.roots["platform"], f"profiles/{profile}.json", profile)
    data = inputs.document(key, path)
    _schema(data, {"schema", "id", "allows"}, 1, key)
    if data["id"] != profile:
        raise ProjectError(f"{key}: expected profile id {profile}")
    _identifiers(data["allows"], f"{key} allows")
    return set(data["allows"])


def _bind(owner, capability, major, candidates, catalog, pins, allowed, profile):
    names = [pins[capability]] if capability in pins else candidates.get(capability, ())
    eligible = []
    reasons = []
    for name in names:
        module = catalog.get(name)
        if module is None:
            reasons.append(f"{name} is not in the catalog")
            continue
        offered = module.data["provides"].get(capability)
        forbidden = set(module.data["uses"]) - allowed
        if offered != major:
            reasons.append(f"{name} offers {capability}@{offered}" if offered else
                           f"{name} does not provide {capability}")
        elif forbidden:
            reasons.append(f"{name} needs {', '.join(sorted(forbidden))} forbidden by profile {profile}")
        else:
            eligible.append(name)
    if len(eligible) == 1:
        return eligible[0]
    if eligible:
        raise ProjectError(f"{owner}: ambiguous {capability}@{major} providers: {', '.join(eligible)}")
    detail = "; ".join(reasons) if reasons else "no provider declared"
    raise ProjectError(f"{owner}: unsatisfied {capability}@{major}: {detail}")


def _select(project, catalog, allowed, profile):
    application = project["application"]
    if application not in catalog or catalog[application].data["kind"] != "component":
        raise ProjectError(f"project application {application}: expected a declared component")

    candidates = defaultdict(list)
    for name, module in sorted(catalog.items()):
        for cap in module.data["provides"]:
            candidates[cap].append(name)
    pending = deque([application])
    discovered = {application}
    edges = {}
    requirements = {}
    bindings = {}
    while pending:
        owner = pending.popleft()
        data = catalog[owner].data
        forbidden = set(data["uses"]) - allowed
        if forbidden:
            raise ProjectError(f"{owner}: {', '.join(sorted(forbidden))} forbidden by profile {profile}")
        deps = set(data["dependencies"])
        for dep in sorted(deps):
            if dep not in catalog or catalog[dep].data["kind"] != "component":
                raise ProjectError(f"{owner}: dependency {dep} must name a declared component")
        for cap, major in sorted(data["requires"].items()):
            if cap in requirements:
                first_major, first_owner = requirements[cap]
                if major != first_major:
                    raise ProjectError(f"{owner} requires {cap}@{major}, {first_owner} requires {cap}@{first_major}")
            else:
                requirements[cap] = (major, owner)
                bindings[cap] = _bind(owner, cap, major, candidates, catalog, project["providers"], allowed, profile)
            deps.add(bindings[cap])
        edges[owner] = sorted(deps)
        pending.extend(sorted(deps - discovered))
        discovered.update(deps)

    unused = project["providers"].keys() - bindings.keys()
    if unused:
        raise ProjectError(f"project: provider pins for unrequested capabilities: {', '.join(sorted(unused))}")

    exported = {}
    for owner in sorted(edges):
        for cap, major in sorted(catalog[owner].data["provides"].items()):
            if cap in exported:
                other, other_major = exported[cap]
                raise ProjectError(f"compiled providers collide: {other} exports {cap}@{other_major}, "
                                   f"{owner} exports {cap}@{major}")
            exported[cap] = (owner, major)
    try:
        order = list(TopologicalSorter(edges).static_order())
    except CycleError as error:
        raise ProjectError(f"dependency cycle: {' -> '.join(error.args[1])}") from error
    return order, dict(sorted(bindings.items()))


def _selected_files(order, catalog, inputs):
    files = {"sources": [], "headers": []}
    exported_headers = {}
    for field, suffix in (("sources", ".c"), ("headers", ".h")):
        owners = {}
        for owner in order:
            module = catalog[owner]
            for reference in sorted(module.data[field]):
                key, path = inputs.locate(module.origin, module.path.parent, reference, owner)
                if path.suffix != suffix:
                    raise ProjectError(f"{owner}: expected {suffix} in {field}, got {reference!r}")
                if path in owners:
                    if field == "sources" or owner == owners[path]:
                        raise ProjectError(f"{owner}: duplicate {field} path {key} also owned by {owners[path]}")
                    if key in inputs.paths:
                        continue
                if field == "headers":
                    previous = exported_headers.get(path.name)
                    if previous and previous[0] != path:
                        raise ProjectError(f"{owner}: header export {path.name} collides: {previous[1]}, {key}")
                    exported_headers[path.name] = (path, key)
                owners[path] = owner
                files[field].append(key)
                inputs.record(key, path)
    return files


def _effective_choice(project, field, override, choices):
    declared = project[field]
    if declared not in choices:
        raise ProjectError(f"project: unsupported {field} {declared!r}")
    if override is None:
        return declared
    if override not in choices:
        raise ProjectError(f"project: unsupported {field} override {override!r}")
    return override


def resolve(project_path, platform_root, *, target=None, profile=None):
    """Return (portable plan, absolute input paths). All digests cover original file bytes."""
    project_path = Path(project_path)
    inputs = _Inputs(project_path.parent.resolve(), Path(platform_root).resolve())
    key, path = inputs.locate("project", inputs.roots["project"], project_path.name, "project")
    project = inputs.document(key, path)
    _schema(project, PROJECT_FIELDS, 2, key)
    if not isinstance(project["name"], str) or not re.fullmatch(r"[a-z][a-z0-9-]{0,47}", project["name"]):
        raise ProjectError(f"{key}: invalid project name")
    target = _effective_choice(project, "target", target, TARGETS)
    profile = _effective_choice(project, "profile", profile, PROFILES)
    _identifier(project["application"], f"{key} application")
    if not isinstance(project["providers"], dict):
        raise ProjectError(f"{key}: providers must map capabilities to module ids")
    for capability, provider in project["providers"].items():
        _identifier(capability, f"{key} capability")
        _identifier(provider, f"{key} {capability} provider")
    allowed = _read_profile(inputs, profile)
    catalog = _catalog(project, inputs)
    order, bindings = _select(project, catalog, allowed, profile)
    files = _selected_files(order, catalog, inputs)
    plan = {"name": project["name"], "target": target, "profile": profile, "modules": order,
            "providers": bindings, **files, "inputs": dict(sorted(inputs.digests.items()))}
    return plan, inputs.paths
