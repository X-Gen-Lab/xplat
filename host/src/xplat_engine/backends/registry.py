"""Select the build implementation for a frozen plan."""
from xplat_engine.backends import BuildBackend
from xplat_engine.infrastructure.files import require
from xplat_engine.plugins.discovery import select_plugin


BUILTIN_BACKENDS = frozenset({"gnu", "native", "sdcc"})


def load_backend(name) -> tuple[BuildBackend, dict]:
    backend, identity = select_plugin("backends", name, __package__, BUILTIN_BACKENDS, attribute="BACKEND")
    for method in ("probe", "prepare", "build", "inspect"):
        require(callable(getattr(backend, method, None)), f"{name}: backend must provide {method}()")
    return backend, identity
