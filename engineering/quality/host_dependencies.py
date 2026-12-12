"""Check the static import graph of the formal Host Engine."""
import ast
from graphlib import CycleError, TopologicalSorter
from importlib.util import resolve_name
from pathlib import PurePosixPath


PACKAGE = PurePosixPath("host/src/xplat_engine")
LAYERS = {
    "cli": {"build", "catalog", "infrastructure", "model", "plugins", "product",
            "resolver", "verification", "workspace"},
    "workspace": {"backends", "catalog", "infrastructure", "model", "plugins", "product", "resolver"},
    "product": {"build", "catalog", "infrastructure", "model", "verification"},
    "build": {"backends", "catalog", "infrastructure", "model", "plugins", "resolver", "verification"},
    "resolver": {"catalog", "infrastructure", "model"},
    "catalog": {"infrastructure", "model"},
    "backends": {"infrastructure", "model", "plugins"},
    "verification": {"infrastructure", "model", "plugins"},
    "plugins": {"infrastructure"},
    "model": {"infrastructure"},
    "infrastructure": set(),
}
FORBIDDEN_IMPORTS = {
    "engineering", "tests", "tools", "simulation", "fleet", "xplat", "xplat_dist",
    "xplat_engine.legacy", "xplat_engine.reference", "xplat_engine.reference_resources", "xplat_engine.sdk",
}
HANDLERS = {
    "__import__", "builtins.__import__", "importlib.import_module", "importlib.metadata.entry_points",
    "importlib.util.spec_from_file_location", "importlib.metadata.EntryPoint.load",
}


def under(name, prefixes):
    return any(name == prefix or name.startswith(prefix + ".") for prefix in prefixes)


def module_name(path):
    parts = path.relative_to(PACKAGE).with_suffix("").parts
    if parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(("xplat_engine", *parts))


def imported_names(tree, package, modules):
    """Resolve absolute and relative imports, including imports of package children."""
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield node.lineno, alias.name
        elif isinstance(node, ast.ImportFrom):
            stem = "." * node.level + (node.module or "")
            try:
                base = resolve_name(stem, package)
            except ImportError:
                yield node.lineno, stem
                continue
            children = {f"{base}.{alias.name}" for alias in node.names}
            # Named submodules own their edges. Names defined inside a
            # file depend on that file.
            for child in sorted(children):
                yield node.lineno, child if child in modules or under(child, FORBIDDEN_IMPORTS) else base


def qualified(expr):
    if isinstance(expr, ast.Name):
        return expr.id
    if isinstance(expr, ast.Attribute):
        return qualified(expr.value) + "." + expr.attr
    if isinstance(expr, ast.Subscript):
        return qualified(expr.value)
    return ""


def aliases(tree):
    names = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update((alias.asname, alias.name) for alias in node.names if alias.asname)
        elif isinstance(node, ast.ImportFrom) and not node.level:
            names.update((alias.asname or alias.name, f"{node.module}.{alias.name}") for alias in node.names)
    return names


def dynamic_imports(tree):
    names = aliases(tree)

    def expanded(expr):
        first, dot, rest = qualified(expr).partition(".")
        return names.get(first, first) + dot + rest

    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            name = expanded(node.func)
            if name in HANDLERS:
                yield node.lineno, "dynamic-import", name
            if under(name, {"sys.path", "sys.meta_path", "sys.path_hooks", "__path__"}):
                if name.rsplit(".", 1)[-1] not in {"copy", "count", "index"}:
                    yield node.lineno, "import-path", name
        elif isinstance(node, (ast.Attribute, ast.Name, ast.Subscript)) and isinstance(node.ctx, (ast.Store, ast.Del)):
            name = expanded(node)
            if name in {"sys.path", "sys.meta_path", "sys.path_hooks", "__path__"}:
                yield node.lineno, "import-path", name


def enclosing_layer(name):
    pieces = name.split(".")
    return pieces[1] if len(pieces) > 1 else ""


def module_graph(root, tracked, issues, exceptions):
    sources = {}
    for path in sorted(tracked):
        if not path.is_relative_to(PACKAGE) or path.suffix != ".py":
            continue
        name = module_name(path)
        if name in sources:
            issues.append(f"ARCH-04 {path}: duplicate Host module identity {name} also supplied by {sources[name]}")
        else:
            sources[name] = path
    edges = {name: set() for name in sources}
    for owner, path in sorted(sources.items()):
        layer = enclosing_layer(owner)
        top_entry = owner in {"xplat_engine", "xplat_engine.__main__"}
        if layer not in LAYERS and not top_entry:
            issues.append(f"ARCH-01 {path}: formal source needs a Host layer")
        try:
            tree = ast.parse((root / path).read_bytes(), filename=str(path))
        except (OSError, SyntaxError) as error:
            issues.append(f"ARCH-04 {path}: {error}")
            continue
        package = owner if path.name == "__init__.py" else owner.rpartition(".")[0]
        for line, imported in imported_names(tree, package, sources):
            if imported == owner:
                continue
            if under(imported, FORBIDDEN_IMPORTS):
                issues.append(f"ARCH-05 {path}:{line}: forbidden Host dependency {imported}")
                continue
            if not under(imported, {"xplat_engine"}) and not imported.startswith("."):
                continue
            if imported not in sources:
                issues.append(f"ARCH-04 {path}:{line}: unresolved Host import {imported}")
                continue
            target = enclosing_layer(imported)
            allowed = target == layer or target in LAYERS.get(layer, set()) or (top_entry and target == "cli")
            edge = (owner, imported)
            if not allowed and not exceptions.accept("host-edge", *edge):
                issues.append(f"ARCH-04 {path}:{line}: {owner} cannot depend on {imported}")
            if not exceptions.accept("host-cycle-edge", *edge):
                edges[owner].add(imported)
        for line, kind, name in dynamic_imports(tree):
            if not exceptions.accept(kind, owner, name):
                issues.append(f"ARCH-16 {path}:{line}: unapproved {kind} {name}")
    try:
        tuple(TopologicalSorter(edges).static_order())
    except CycleError as error:
        issues.append("ARCH-04 Host import cycle: " + " → ".join(error.args[1]))
    return edges
