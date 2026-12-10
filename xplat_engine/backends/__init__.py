"""Build plugins consume a closed IR and a fresh, hash-verified staging tree."""
from importlib import import_module, metadata
import inspect
import json
from pathlib import Path
import re
from typing import Protocol

from xplat_engine.sdk import xplat


class BuildBackend(Protocol):
    def probe(self, plan, env):
        """Return (local tools, portable toolchain fingerprint)."""

    def prepare(self, plan, stage, tools, env):
        """Return (private build inputs, portable compiler dependency fingerprints)."""

    def build(self, plan, stage, prepared, tools, env):
        """Write the selected deliverables as regular files under stage/image."""

    def inspect(self, plan, image, tools, env):
        """Return measured resource usage for the completed image."""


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
        return obj, {"module": module_name, "sha256": xplat.file_hash(Path(inspect.getfile(module)))}
    entry = installed[0]
    dist = entry.dist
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
        if path.is_file():
            files[str(member)] = xplat.file_hash(path)
    if not files:
        raise ValueError(f"{name}: install a wheel with a file inventory to lock this plugin")
    return entry.load(), {"entry_point": entry.value, "distribution": dist.name,
                          "version": dist.version, "sha256": xplat.sha(xplat.encoded(files))}
