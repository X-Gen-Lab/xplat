"""Inventory installed wheel files and their resolved dependency identities."""
from importlib import metadata
import json

from xplat_engine.infrastructure.files import encoded, file_hash, require, sha
from xplat_engine.plugins.inputs import direct_origin_matches, module_name as import_name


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
