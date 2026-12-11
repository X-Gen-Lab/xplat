"""Load shipped implementations or content-locked installed entry points."""
from importlib import import_module, metadata
import inspect
from pathlib import Path
import re
import sys

from xplat_engine.infrastructure.files import file_hash
from xplat_engine.plugins.actions import BoundPlugin, PluginActions
from xplat_engine.plugins.identity import dependency_identities, distribution_identity
from xplat_engine.plugins.inputs import wheel_imports


def select_plugin(group, name, builtin_package, builtin_names, attribute=None):
    """Resolve shipped plugins or installed entry points; return implementation and identity."""
    if not isinstance(name, str) or not re.fullmatch(r"[a-z][a-z0-9]*(?:[._-][a-z0-9]+)*", name):
        raise ValueError(f"invalid {group} plugin name: {name!r}")
    slug = name.replace("-", "_")
    module_name = builtin_package + "." + slug
    installed = list(metadata.entry_points(group="xplat." + group, name=name))
    builtin = slug in builtin_names
    if len(installed) + builtin != 1:
        raise ValueError(f"expected one installed {group} plugin named {name}")
    if builtin:
        try:
            module = import_module(module_name)
        except ModuleNotFoundError as error:
            raise ValueError(f"{name}: missing plugin dependency {error.name}") from error
        obj = getattr(module, attribute, module) if attribute else module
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
