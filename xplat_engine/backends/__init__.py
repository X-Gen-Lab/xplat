"""Build plugins consume a closed IR and a fresh, hash-verified staging tree."""
from importlib import import_module, metadata
import inspect
import json
from pathlib import Path
import re
import sys
from typing import Protocol

from xplat_engine.common import encoded, file_hash, require, sha
from xplat_engine.plugin_actions import BoundPlugin, PluginActions
from xplat_engine.plugin_inputs import direct_origin_matches, module_name as import_name, wheel_imports


class BuildBackend(Protocol):
    def probe(self, plan, env):
        """Return (local tools, portable toolchain fingerprint)."""

    def prepare(self, plan, stage, tools, env):
        """Return (private build inputs, portable compiler dependency fingerprints)."""

    def build(self, plan, stage, prepared, tools, env):
        """Write the selected deliverables as regular files under stage/image."""

    def inspect(self, plan, image, tools, env):
        """Return measured resource usage for the completed image."""


def module_closures(plan):
    closures = {}
    for name in plan.get("modules", ()):
        if name in plan.get("packages", {}):
            visible = {name}
            for dependency in plan["module_graph"][name]:
                visible.update(closures[dependency])
            closures[name] = visible
    return closures


def compiler_inputs(plan, stage):
    """Map each translation unit to the staged files its module may consume."""
    packages = plan.get("packages", {})
    headers = {stage / key for key in plan["headers"]}
    module_headers = {name: {stage / key for key in package["headers"]} for name, package in packages.items()}
    # Board, source-archive and generated headers are target inputs. Component and
    # Provider headers are available only through their frozen dependency edges.
    target_headers = headers.difference(*module_headers.values())
    result = {}
    for name, reachable in module_closures(plan).items():
        visible = target_headers.union(*(module_headers[other] for other in reachable))
        for key in packages[name]["sources"]:
            result[key] = visible | {stage / key}
    for key in plan["sources"]:
        if key not in result:
            result[key] = headers | {stage / key}
    return result


def check_symbol_dependencies(plan, symbols):
    """Require strong references to resolve within the declared module closure."""
    accessible = module_closures(plan)
    owners = {key: name for name, pkg in plan.get("packages", {}).items() for key in pkg["sources"]}
    definitions = {}
    required = []
    for source, symbol, kind in symbols:
        owner = owners.get(source)
        if kind == "U":
            if owner is not None:
                required.append((owner, source, symbol))
        else:
            definitions.setdefault(symbol, set()).add((owner, kind == "weak"))
    for owner, source, symbol in required:
        offering = definitions.get(symbol, ())
        # The target owns startup entry points and can declare overridable hooks.
        if not offering or any(provider is None for provider, _ in offering):
            continue
        strong = {provider for provider, weak in offering if not weak}
        candidates = strong or {provider for provider, _ in offering}
        unrelated = candidates - accessible[owner]
        if unrelated:
            providers = ", ".join(sorted(unrelated))
            raise ValueError(f"{source}: {owner} references {symbol} from {providers} without a dependency")


def plugin(group, name):
    """Resolve shipped plugins or installed entry points; return implementation and identity."""
    if not isinstance(name, str) or not re.fullmatch(r"[a-z][a-z0-9]*(?:[._-][a-z0-9]+)*", name):
        raise ValueError(f"invalid {group} plugin name: {name!r}")
    module_name = "xplat_engine." + group + "." + name.replace("-", "_")
    installed = list(metadata.entry_points(group="xplat." + group, name=name))
    try:
        module = import_module(module_name)
    except ModuleNotFoundError as error:
        if error.name != module_name and not module_name.startswith(error.name + "."):
            raise ValueError(f"{name}: missing plugin dependency {error.name}") from error
        module = None
    if len(installed) + (module is not None) != 1:
        raise ValueError(f"expected one installed {group} plugin named {name}")
    if module is not None:
        obj = getattr(module, "BACKEND", module) if group == "backends" else module
        return obj, {"module": module_name, "sha256": file_hash(Path(inspect.getfile(module)))}
    entry = installed[0]
    imports = {}
    members = set()
    identity = distribution_identity(entry.dist, imports, members)
    if entry.dist.requires:
        identity["dependencies"] = dependency_identities(entry.dist, entry.extras, imports, members)
    wheel_imports.bind(imports, entry.module)
    actions = PluginActions(imports.keys(), members)
    with actions.scope(None):
        obj = entry.load()
    module = sys.modules[entry.module]
    external = actions.configure(getattr(obj, "XPLAT_INPUTS", getattr(module, "XPLAT_INPUTS", {})))
    native = {name: actions.observed.program(path) for name, (path, _) in imports.items() if path.suffix != ".py"}
    if native:
        external["extension_runtime"] = native
    if external:
        identity["external"] = external
    return BoundPlugin(obj, actions), dict(identity, entry_point=entry.value)


def distribution_identity(dist, imports=None, members=None):
    name = dist.name
    origin = json.loads(dist.read_text("direct_url.json") or "{}")
    if origin.get("dir_info", {}).get("editable"):
        raise ValueError(f"{name}: install a wheel to lock all plugin source files")
    files = {}
    for member in dist.files or ():
        # pip regenerates these records with the source URI, local paths and installer details.
        installer_file = (len(member.parts) == 2 and member.parts[0].endswith(".dist-info")
                          and member.name in {"direct_url.json", "RECORD", "INSTALLER", "REQUESTED"})
        if installer_file or ".." in member.parts or member.suffix in {".pyc", ".pyo"}:
            continue
        path = dist.locate_file(member)
        require(path.is_file(), f"{name}: missing installed plugin file {member}")
        digest = files[str(member)] = file_hash(path)
        if members is not None:
            members.add(path.resolve())
        module = import_name(member)
        if module and imports is not None:
            value = (path.resolve(), digest)
            require(module not in imports or imports[module] == value, f"conflicting plugin module: {module}")
            imports[module] = value
    if not files:
        raise ValueError(f"{name}: install a wheel with a file inventory to lock this plugin")
    return {"distribution": dist.name, "version": dist.version, "sha256": sha(encoded(files))}


def dependency_identities(root, entry_extras, imports=None, members=None):
    """Lock the installed PEP 508 dependency closure selected for this entry point."""
    try:
        from packaging.requirements import Requirement
        from packaging.utils import canonicalize_name
    except ImportError as error:
        raise ValueError("plugins with Python dependencies require packaging; install xplat-engine[plugins]") from error

    pending = [(root, "")]
    pending.extend((root, extra) for extra in entry_extras)
    seen = set()
    identities = {}
    root_name = canonicalize_name(root.name)
    while pending:
        parent, extra = pending.pop()
        key = (canonicalize_name(parent.name), extra)
        if key in seen:
            continue
        seen.add(key)
        for raw in parent.requires or ():
            requirement = Requirement(raw)
            if requirement.marker and not requirement.marker.evaluate({"extra": extra}):
                continue
            try:
                dependency = metadata.distribution(requirement.name)
            except metadata.PackageNotFoundError as error:
                raise ValueError(f"{parent.name}: missing plugin dependency {requirement}") from error
            if not requirement.specifier.contains(dependency.version, prereleases=True):
                raise ValueError(f"{parent.name}: {requirement} conflicts with installed {dependency.version}")
            if requirement.url:
                origin = json.loads(dependency.read_text("direct_url.json") or "{}")
                require(direct_origin_matches(requirement.url, origin),
                        f"{parent.name}: installed origin does not satisfy the direct reference for {requirement.name}")
            name = canonicalize_name(dependency.name)
            if name != root_name and name not in identities:
                identities[name] = distribution_identity(dependency, imports, members)
            pending.append((dependency, ""))
            pending.extend((dependency, selected) for selected in requirement.extras)
    return identities
