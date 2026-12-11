"""Validate a multi-image product declaration and order its build graph."""
from graphlib import CycleError, TopologicalSorter
import re

from xplat_engine.infrastructure.files import require as _require
from xplat_engine.model.manifest import _parse_document


IDENTIFIER = re.compile(r"[a-z][a-z0-9._-]{0,63}")


def _checked_id(value):
    _require(isinstance(value, str) and IDENTIFIER.fullmatch(value), "invalid product id")
    return value


def declared_product_id(path):
    value = _parse_document(path.read_bytes(), path.suffix.lower(), path)
    return _checked_id(value.get("id") if isinstance(value, dict) else None)


def _manifest_path(ref, path, root, *, must_exist=True):
    _require(isinstance(ref, str) and ref and not ref.startswith("/") and "\\" not in ref and ":" not in ref,
             f"invalid product project reference {ref!r}")
    base = root if ref.startswith("@xplat/") else path.parent
    result = (base / ref.removeprefix("@xplat/")).resolve()
    _require(result.is_relative_to(base.resolve()), f"project escapes root: {ref}")
    _require(not must_exist or result.is_file(), f"missing project {ref}")
    return result


def load_product(path, root, raw=None, *, verify_only=False):
    """Return the product and images in a deterministic dependency order."""
    product = _parse_document(raw if raw is not None else path.read_bytes(), path.suffix.lower(), path)
    _require(isinstance(product, dict) and set(product) - {"notices"} == {"schema", "kind", "id", "version", "images"}
             and type(product["schema"]) is int and product["schema"] == 1
             and product["kind"] == "product", "expected a product schema 1 document")
    _checked_id(product["id"])
    _require(isinstance(product["version"], str) and re.fullmatch(r"(?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*)){2}", product["version"]),
             "invalid product version")
    _require(isinstance(product["images"], list) and product["images"], "expected product images")
    notices = product.get("notices", {})
    _require(isinstance(notices, dict), "expected a mapping of product notices")
    for name, ref in notices.items():
        _require(isinstance(name, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", name),
                 f"invalid product notice name: {name!r}")
        _manifest_path(ref, path, root, must_exist=not verify_only)
    by_id, graph, board_revisions, identities = {}, {}, {}, set()
    fields = {"id", "node", "image", "target", "profile", "board", "revision", "project", "depends_on"}
    for row in product["images"]:
        _require(isinstance(row, dict) and set(row) == fields, "invalid product image fields")
        for key in sorted(fields - {"project", "depends_on"}):
            _require(isinstance(row[key], str) and IDENTIFIER.fullmatch(row[key]), f"invalid image {key}")
        key, node = row["id"], row["node"]
        pair = (node, row["image"])
        _require(key not in by_id and pair not in identities, f"duplicate image identity {key}, {pair}")
        identities.add(pair)
        identity = (row["board"], row["revision"])
        _require(board_revisions.setdefault(node, identity) == identity, f"conflicting board identity for {node}")
        _manifest_path(row["project"], path, root, must_exist=not verify_only)
        deps = row["depends_on"]
        _require(isinstance(deps, list) and all(isinstance(d, str) for d in deps) and len(deps) == len(set(deps)),
                 f"{key}: invalid image dependencies")
        graph[key] = sorted(deps)
        by_id[key] = row
    for key, deps in graph.items():
        _require(set(deps) <= by_id.keys(), f"{key}: unknown image dependency")
    try:
        order = TopologicalSorter(dict(sorted(graph.items()))).static_order()
        return product, [by_id[key] for key in order]
    except CycleError as error:
        raise ValueError(f"product image cycle: {' -> '.join(error.args[1])}") from error
