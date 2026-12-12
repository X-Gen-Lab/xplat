"""Locate SDK data independently of the installed Host Engine code."""
import os
from pathlib import Path

from xplat_engine.infrastructure.files import shipped_root
from xplat_engine.model.manifest import ProjectError


def _engine_version():
    # Only consult metadata alongside the imported engine. A checkout may
    # coexist with an unrelated wheel on the interpreter's search path.
    package = Path(__file__).resolve().parents[1]
    if shipped_root() != package / "_platform":
        return (shipped_root() / "VERSION").read_bytes(), False
    from importlib.metadata import distributions
    installed = list(distributions(name="xplat-engine", path=[str(package.parent)]))
    if len(installed) == 1 and installed[0].version:
        return (installed[0].version + "\n").encode(), True
    if installed or shipped_root().is_dir():
        raise ProjectError("invalid XPlat engine version metadata. Please reinstall the wheel.")
    return None, False


def platform_root():
    selected = os.getenv("XPLAT_ROOT")
    root = Path(selected).expanduser().resolve() if selected else shipped_root()
    remedy = "unset XPLAT_ROOT, reinstall the wheel or select a matching platform bundle"
    if not (root / "platform/profiles/host.json").is_file() or not (root / "platform/targets").is_dir():
        raise ProjectError(f"invalid XPlat platform directory: {root}. Please {remedy}.")
    expected, installed = _engine_version()
    actual = root / "VERSION"
    # Only development catalogs used from source can be unversioned.
    if (installed or actual.exists() or actual.is_symlink()) and (
            not actual.is_file() or actual.read_bytes() != expected):
        raise ProjectError(f"platform VERSION differs from the engine. Please {remedy}.")
    return root
