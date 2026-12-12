"""Check Platform declarations and their tracked C inputs without invoking a toolchain."""
from collections import defaultdict
from dataclasses import dataclass
from graphlib import CycleError, TopologicalSorter
import hashlib
import json
import math
import posixpath
from pathlib import PurePosixPath
import re

from jsonschema import Draft202012Validator, RefResolver
from jsonschema.exceptions import RefResolutionError, SchemaError, ValidationError


PLATFORM = PurePosixPath("platform")
CATALOGS = {"components", "contracts", "providers"}
PUBLIC_SCHEMAS = {"composition.schema.json", "hardware.schema.json", "product.schema.json"}
STANDARD_HEADERS = set((
    "assert.h complex.h ctype.h errno.h fenv.h float.h inttypes.h iso646.h limits.h locale.h math.h "
    "setjmp.h signal.h stdarg.h stdbool.h stddef.h stdint.h stdio.h stdlib.h string.h tgmath.h time.h wchar.h wctype.h"
).split())
HARDWARE_LINKS = {
    "board": {"part": "part", "soc": "soc", "module": "module"},
    "module": {"part": "part"},
    "part": {"soc": "soc"},
    "soc": {"core": "core"},
    "core": {"architecture": "architecture"},
}


def unique_keys(pairs):
    value = {}
    for key, item in pairs:
        if key in value:
            raise ValueError(f"duplicate JSON key {key}")
        value[key] = item
    return value


def invalid_number(number):
    raise ValueError(f"{number} is not a JSON number")


def finite_float(number):
    value = float(number)
    if not math.isfinite(value):
        raise ValueError(f"{number} is outside the finite JSON number range")
    return value


def read_json(path):
    return json.loads(path.read_bytes(), object_pairs_hook=unique_keys, parse_constant=invalid_number,
                      parse_float=finite_float)


def reference(owner, value):
    if not isinstance(value, str) or not value or re.search(r"[:\\\x00-\x1f]", value) or value.startswith("/"):
        raise ValueError(f"invalid Platform reference {value!r}")
    source = PurePosixPath(value.removeprefix("@xplat/")) if value.startswith("@xplat/") else owner.parent / value
    path = PurePosixPath(posixpath.normpath(source.as_posix()))
    if not path.is_relative_to(PLATFORM):
        raise ValueError(f"reference leaves Platform: {value!r}")
    return path


def array(value, field):
    items = value.get(field, [])
    if not isinstance(items, list) or not all(isinstance(item, str) and item for item in items):
        raise ValueError(f"{field} must be a list of nonempty strings")
    if len(set(items)) != len(items):
        raise ValueError(f"{field} contains duplicate values")
    return items


def declared_files(owner, value, tracked, directories, extra=()):
    files = defaultdict(set)
    for field in ("sources", "headers", "include_dirs", *extra):
        for path in array(value, field):
            referenced = reference(owner, path)
            catalog = directories if field == "include_dirs" else tracked
            if referenced not in catalog:
                raise ValueError(f"{field} references an untracked input: {path!r} ({referenced})")
            files[field].add(referenced)
    return files


def pointers(value):
    if isinstance(value, list):
        for item in value:
            yield from pointers(item)
    elif isinstance(value, dict):
        if "$ref" in value:
            yield value["$ref"]
        for item in value.values():
            yield from pointers(item)


def schema_pointers(documents, path, schema):
    if schema.get("$schema") != "https://json-schema.org/draft/2020-12/schema":
        raise ValueError("expected JSON Schema Draft 2020-12")
    for value in pointers(schema):
        location, delimiter, fragment = value.partition("#")
        candidate = documents.get(reference(path, location)) if location else schema
        try:
            if delimiter and fragment and not fragment.startswith("/"):
                raise ValueError("expected a JSON pointer")
            for name in fragment.split("/")[1:]:
                key = name.replace("~1", "/").replace("~0", "~")
                candidate = candidate[int(key)] if isinstance(candidate, list) else candidate[key]
        except (KeyError, IndexError, TypeError, ValueError) as error:
            raise ValueError(f"unresolved JSON Schema reference {value!r}") from error
        if not isinstance(candidate, (bool, dict)):
            raise ValueError(f"JSON Schema reference {value!r} does not identify a schema")


class CheckoutSchemas(RefResolver):
    def resolve_remote(self, uri):
        raise ValueError(f"schema reference is absent from the checkout: {uri}")


def schema_validators(root, documents, issues):
    schemas = {path: value for path, value in documents.items()
               if path.is_relative_to(PLATFORM / "schemas") and path.name.endswith(".schema.json")}
    store = {(root / path).as_uri(): doc for path, doc in schemas.items()}
    validators = {}
    schema_root = PLATFORM / "schemas"
    for name in sorted(PUBLIC_SCHEMAS):
        canonical = schema_root / name
        if canonical not in schemas:
            issues.append(f"ARCH-02 {canonical}: required public schema is missing")
    for path, schema in schemas.items():
        try:
            if path.name in PUBLIC_SCHEMAS and path.parent != schema_root:
                raise ValueError(f"duplicate public schema identity, owned by {schema_root / path.name}")
            Draft202012Validator.check_schema(schema)
            schema_pointers(schemas, path, schema)
            resolver = CheckoutSchemas((root / path).as_uri(), schema, store=store)
            validators[path] = Draft202012Validator(schema, resolver=resolver)
        except (AttributeError, KeyError, TypeError, ValueError, SchemaError) as error:
            detail = error.message if isinstance(error, SchemaError) else str(error)
            issues.append(f"ARCH-02 {path}: {detail}")
    return validators


def declaration_schema(path, value):
    kind = value.get("kind")
    if (path.name in {"component.json", "provider.json", "project.json"} or
            kind in {"component", "provider", "target"} or path.is_relative_to(PLATFORM / "profiles")):
        return "composition.schema.json"
    if any(path.is_relative_to(PLATFORM / "hardware" / layer) for layer in
           ("architectures", "cores", "socs", "parts", "modules", "boards")):
        return "hardware.schema.json"
    if kind == "product" or path.is_relative_to("products") and path.name == "product.json":
        return "product.schema.json"
    return None


@dataclass(frozen=True)
class Module:
    path: PurePosixPath
    name: str
    category: str
    files: dict
    depends: frozenset


def match(value, pattern, field):
    if not isinstance(value, str) or not re.fullmatch(pattern, value):
        raise ValueError(f"{field} has invalid value {value!r}")


def module_declaration(path, value, tracked, directories, exceptions):
    category = path.parts[1]
    if category not in CATALOGS:
        raise ValueError("a Platform component or Provider must belong to its own catalog")
    expected = "provider" if category == "providers" else "component"
    if type(value.get("schema")) is not int or value["schema"] != 2 or value.get("kind") != expected:
        raise ValueError(f"expected a schema 2 {expected} in {category}")
    required = {"schema", "kind", "id", "version", "sources", "headers", "dependencies", "provides", "requires", "uses"}
    if required - value.keys():
        raise ValueError(f"missing module fields {', '.join(sorted(required - value.keys()))}")
    identifier = r"[a-z][a-z0-9]*(?:[._-][a-z0-9]+)*"
    match(value["id"], identifier, "module id")
    match(value["version"], r"(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)", "module version")
    for field in ("requires", "provides"):
        capabilities = value[field]
        if not isinstance(capabilities, dict):
            raise ValueError(f"{field} must map capability IDs to contract majors")
        for key, version in capabilities.items():
            match(key, identifier, field)
            if type(version) is not int or version < 1:
                raise ValueError(f"{field}.{key}: expected a positive contract major")
    depends = frozenset(array(value, "dependencies"))
    for name in sorted(depends | set(array(value, "uses"))):
        match(name, identifier, "dependency or usage")
    files = declared_files(path, value, tracked, directories)
    for field, suffix in (("sources", ".c"), ("headers", ".h")):
        for referenced in sorted(files[field]):
            if referenced.suffix != suffix:
                raise ValueError(f"{field} must identify a {suffix} file: {referenced}")
            if not referenced.is_relative_to(path.parent) and not exceptions.accept("module-ownership", str(path), str(referenced)):
                raise ValueError(f"ARCH-07 {field} must be owned by the declaring module: {referenced}")
    return Module(path, value["id"], category, files, depends)


def require_kind(documents, path, name, expected):
    target = reference(path, name)
    if documents.get(target, {}).get("kind") not in expected:
        raise ValueError(f"{name!r} ({target}) must refer to a tracked {' or '.join(sorted(expected))} declaration")


def target_references(root, documents, path, value, tracked, directories):
    if value.get("kind") != "target" or value.get("id") != path.stem:
        raise ValueError("target kind and ID must match the catalog filename")
    files = declared_files(path, value, tracked, directories, extra=("manifests",))
    for item in sorted(files["manifests"]):
        if documents.get(item, {}).get("kind") not in {"component", "provider"}:
            raise ValueError(f"target module reference is not a component or Provider: {item}")
    board, revision = value.get("board"), value.get("revision")
    name = value.get("hardware", f"@xplat/platform/hardware/boards/{board}/{revision}.json")
    if "hardware" in value or reference(path, name) in documents or value.get("domain") != "native-owned":
        require_kind(documents, path, name, {"board"})
        spec = documents[reference(path, name)]
        if (spec.get("id"), spec.get("revision")) != (board, revision):
            raise ValueError(f"board package {name!r} does not match {board}@{revision}")
    for role, name in value.get("files", {}).items():
        file = reference(path, name)
        if file not in tracked:
            raise ValueError(f"{role} refers to an untracked input {file}")
    for archive in value.get("archives", []):
        file = reference(path, archive["file"])
        if file not in tracked or hashlib.sha256((root / file).read_bytes()).hexdigest() != archive["sha256"]:
            raise ValueError(f"archive does not match the pinned digest: {file}")
    return files["sources"] | files["headers"] | {reference(path, name) for name in value.get("files", {}).values()}


def include_lines(source):
    text = source.read_text(encoding="utf-8").replace("\\\n", "")
    text = re.sub(r"/\*.*?\*/", lambda m: "\n" * m.group().count("\n") + " ", text, flags=re.DOTALL)
    for line, value in enumerate(text.splitlines(), 1):
        match = re.match(r'\s*#\s*(?:include|include_next)\s+(.+)', value)
        if match:
            include = re.match(r'(?:"([^"]+)"|<([^>]+)>)', match[1])
            if include:
                yield line, include[1] or include[2], include[2] is not None
            else:
                yield line, match[1].strip(), False


def check_contract_headers(root, tracked, modules, issues):
    headers = defaultdict(set)
    owners = {}
    for owner in modules.values():
        if owner.category == "contracts":
            for path in owner.files["headers"]:
                headers[path.name].add(path)
                if path in owners:
                    issues.append(f"ARCH-02 {path}: public contract header belongs to both {owners[path]} and {owner.name}")
                owners[path] = owner.name
    for path in sorted(tracked):
        if not path.is_relative_to("platform/contracts") or path.suffix != ".h" or "tests" in path.parts[2:-1]:
            continue
        if path not in owners:
            issues.append(f"ARCH-07 {path}: public contract header has no owning contract manifest")
        own = modules.get(owners.get(path))
        for line, name, system in include_lines(root / path):
            if system and name in STANDARD_HEADERS:
                continue
            local = PurePosixPath(posixpath.normpath(str(path.parent / name)))
            sibling = headers[PurePosixPath(name).name] if "/" not in name else {local} & owners.keys()
            allowed = {own.name, *own.depends} if own else set()
            if local in tracked:
                sibling = {local}
            if not sibling or not any(owners.get(candidate) in allowed for candidate in sibling):
                issues.append(f"ARCH-06 {path}:{line}: undeclared contract include {name!r}")


def check_module_edges(modules, external, issues):
    graph = {}
    for name, module in sorted(modules.items()):
        graph[name] = module.depends & modules.keys()
        for dependency in sorted(module.depends):
            other = modules.get(dependency)
            if dependency in external and module.category != "contracts":
                continue
            if other is None:
                issues.append(f"ARCH-08 {module.path}: missing module {dependency}")
            elif module.category == "contracts" and other.category != "contracts":
                issues.append(f"ARCH-06 {module.path}: contract depends on implementation {other.path}")
            elif module.category == "components" and other.category == "providers":
                issues.append(f"ARCH-08 {module.path}: component must depend on a contract for {other.path}")
    try:
        tuple(TopologicalSorter(graph).static_order())
    except CycleError as error:
        issues.append("ARCH-04 Platform module cycle: " + " → ".join(error.args[1]))


def check_owned_includes(root, tracked, modules, issues):
    """Reject known sibling C headers that the compiler should not make visible."""
    declared = defaultdict(set)
    by_name = defaultdict(set)
    for module in modules.values():
        for header in module.files["headers"]:
            declared[header].add(module.name)
    for path in tracked:
        if path.is_relative_to(PLATFORM) and path.suffix == ".h":
            by_name[path.name].add(path)
    for module in modules.values():
        if module.category == "contracts":
            continue
        reachable = {module.name}
        pending = list(module.depends)
        while pending:
            dependency = pending.pop()
            if dependency in modules and dependency not in reachable:
                reachable.add(dependency)
                pending.extend(modules[dependency].depends - reachable)
        for source in sorted(module.files["sources"] | module.files["headers"]):
            for line, name, system in include_lines(root / source):
                if system and name in STANDARD_HEADERS:
                    continue
                local = PurePosixPath(posixpath.normpath(str(source.parent / name)))
                candidates = {local} if local in tracked else {
                    path for path in by_name[PurePosixPath(name).name]
                    if path.as_posix().endswith("/" + name)
                }
                # Native, third-party and generated headers are checked against
                # the selected input closure by the compiler and the backend.
                if candidates and not any(candidate.is_relative_to(module.path.parent)
                                          or declared[candidate] & reachable for candidate in candidates):
                    issues.append(f"ARCH-08 {source}:{line}: {module.name} includes undeclared platform header {name!r}")


def external_modules(documents, issues):
    path = PurePosixPath("platform/dependencies/upstream.lock.json")
    if path not in documents:
        return set()
    try:
        value = documents[path]
        if value["schema"] != 1 or not isinstance(value["packages"], dict):
            raise ValueError("expected schema-1 upstream package lock")
        packages = set()
        for key, package in sorted(value["packages"].items()):
            match(package["commit"], r"[0-9a-f]{40}", f"{key} upstream commitment")
            if package["module"] is not None:
                for record in package["files"].values():
                    match(record["sha256"], r"[0-9a-f]{64}", f"{key} input digest")
                packages.add(key)
        return packages
    except (AttributeError, KeyError, TypeError, ValueError) as error:
        issues.append(f"ARCH-08 {path}: {error}")
        return set()


def check_platform(root, tracked, directories, issues, exceptions):
    documents = {}
    for path in sorted(tracked):
        if not path.is_relative_to(PLATFORM) and not (path.parts[0] in {"examples", "products"} and
                                                    path.name in {"project.json", "product.json"}):
            continue
        if path.suffix != ".json":
            continue
        try:
            value = read_json(root / path)
            if isinstance(value, dict):
                documents[path] = value
            elif path.name in {"component.json", "provider.json", "project.json", "product.json"} or path.parts[1] in {
                    "hardware", "profiles", "targets", "schemas"}:
                raise ValueError("expected a JSON object")
        except (OSError, ValueError) as error:
            issues.append(f"ARCH-02 {path}: {error}")
    modules = {}
    declared_inputs = set()
    validators = schema_validators(root, documents, issues)
    for path, value in documents.items():
        schema_name = declaration_schema(path, value)
        validator = validators.get(PLATFORM / "schemas" / schema_name) if schema_name is not None else None
        if validator is not None:
            try:
                validator.validate(value)
            except (RefResolutionError, ValidationError, ValueError) as error:
                detail = error.message if isinstance(error, ValidationError) else str(error)
                issues.append(f"ARCH-02 {path}: invalid public declaration: {detail}")
        try:
            if path.name in {"component.json", "provider.json"} or value.get("kind") in {"component", "provider"}:
                module = module_declaration(path, value, tracked, directories, exceptions)
                if module.name in modules:
                    raise ValueError(f"duplicate module ID {module.name} already owned by {modules[module.name].path}")
                modules[module.name] = module
                declared_inputs.update(module.files["sources"] | module.files["headers"])
            if path.is_relative_to(PLATFORM / "targets"):
                declared_inputs.update(target_references(root, documents, path, value, tracked, directories))
            kind = value.get("kind")
            if path.parts[1] == "hardware" and kind in HARDWARE_LINKS:
                for field, parent in HARDWARE_LINKS[kind].items():
                    if field in value:
                        require_kind(documents, path, value[field], {parent})
        except (AttributeError, KeyError, TypeError, ValueError) as error:
            issues.append(f"ARCH-02 {path}: {error}")
    for path in sorted(tracked - declared_inputs):
        if not path.is_relative_to(PLATFORM) or path.parts[1] not in CATALOGS or path.suffix not in {
                ".c", ".h", ".ld", ".s", ".S"}:
            continue
        direct_test = any(path.is_relative_to(module.path.parent / "tests") for module in modules.values())
        if not direct_test:
            issues.append(f"ARCH-07 {path}: Platform input has no owning declaration")
    check_module_edges(modules, external_modules(documents, issues), issues)
    check_contract_headers(root, tracked, modules, issues)
    check_owned_includes(root, tracked, modules, issues)
