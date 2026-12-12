"""Static Python import graph primitives for the recovery audit."""
import ast


def local_module(path):
    names = path.removesuffix(".py").removesuffix("/__init__").split("/")
    return ".".join(names)


def import_edges(path, syntax, modules, add):
    owner = local_module(path)
    package = owner if path.endswith("/__init__.py") else owner.rpartition(".")[0]
    parents = {child: node for node in ast.walk(syntax) for child in ast.iter_child_nodes(node)}
    for node in ast.walk(syntax):
        if isinstance(node, ast.Import):
            imports = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                parts = package.split(".")
                if node.level > len(parts) or not package:
                    continue
                parts = parts[:len(parts) - node.level + 1]
                prefix = ".".join([*parts, *([node.module] if node.module else [])])
            else:
                prefix = node.module or ""
            imports = [prefix, *[prefix + "." + alias.name for alias in node.names]]
            if prefix == "xplat_engine.sdk":
                imports.extend(alias.name for alias in node.names if alias.name in ("tools", "xplat"))
        else:
            continue
        ancestors = []
        parent = parents.get(node)
        while parent:
            ancestors.append(parent)
            parent = parents.get(parent)
        phase = ("deferred" if any(isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef))
                                  for item in ancestors) else "module")
        for name in imports:
            if name in modules and modules[name] != path:
                relationship = ("python-sdk-bridge" if isinstance(node, ast.ImportFrom)
                                and prefix == "xplat_engine.sdk" and name in ("tools", "xplat")
                                else "python-import")
                add(path, modules[name], relationship, f"{node.lineno}: {name} ({phase})")


def strongly_connected(graph):
    """Find mutually reachable sets in a small graph."""
    def reachable(start):
        seen = set()
        to_visit = list(graph[start])
        while to_visit:
            node = to_visit.pop()
            if node not in seen:
                seen.add(node)
                to_visit.extend(graph.get(node, ()))
        return seen

    remaining = set(graph)
    groups = []
    while remaining:
        start = min(remaining)
        group = {start} | {end for end in reachable(start) if start in reachable(end)}
        remaining -= group
        if len(group) > 1:
            groups.append(sorted(group))
    return groups
