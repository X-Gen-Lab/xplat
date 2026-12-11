"""Source target descriptions from the platform or a consumer declaration."""
from dataclasses import dataclass
from pathlib import Path

from .manifest import ProjectError, fields, identifier, schema, strings


@dataclass
class Declaration:
    origin: str
    key: str
    path: Path
    data: dict


def declaration(inputs, name, origin, directory, owner):
    origin, key, path = inputs.reference(name, origin, directory, owner)
    return Declaration(origin, key, path, inputs.document(key, path))


def abi_properties(values, owner):
    if not isinstance(values, dict):
        raise ProjectError(f"{owner}: abi must be an object")
    for name, value in values.items():
        identifier(name, owner)
        if isinstance(value, list):
            strings(value, f"{owner} {name}")
        elif type(value) not in (bool, int, str):
            raise ProjectError(f"{owner}: invalid ABI property {name}")


def incompatible_abi(requires, abi):
    for key, expected in sorted(requires.items()):
        actual = abi.get(key)
        matched = (isinstance(actual, list) and set(expected) <= set(actual)
                   if isinstance(expected, list) else type(actual) is type(expected) and expected == actual)
        if not matched:
            return f"ABI {key} requires {expected!r}, target offers {actual!r}"
    return None


def hardware_claims(data, owner):
    claims = data.get("hardware_claims", [])
    if not isinstance(claims, list):
        raise ProjectError(f"{owner}: hardware_claims must be a list")
    for claim in claims:
        fields(claim, {"resource"}, f"{owner} hardware_claims", {"frequency_hz", "requires", "source", "request"})


def test_plan(spec, owner):
    if not isinstance(spec, dict) or "executor" not in spec:
        raise ProjectError(f"{owner}: test must declare an executor (or null)")
    if spec["executor"] is not None:
        identifier(spec["executor"], f"{owner} executor")


def target_declaration(inputs, name, origin, directory):
    doc = declaration(inputs, name, origin, directory, "target manifest")
    data, owner = doc.data, doc.key
    schema(data, {"schema", "kind", "id", "board", "domain", "image", "backend", "config", "test"},
           1, owner, {"abi", "revision", "hardware", "manifests", "providers", "sources", "headers",
                      "files", "archives", "include_dirs", "budget", "owner", "hardware_claims"})
    if data["kind"] != "target":
        raise ProjectError(f"{owner}: expected kind target")
    for key in ("id", "board", "domain", "image", "backend"):
        identifier(data[key], f"{owner} {key}")
    if data.get("owner", "platform-owned") not in ("platform-owned", "native-owned"):
        raise ProjectError(f"{owner}: expected platform-owned or native-owned")
    if "revision" in data:
        identifier(data["revision"], f"{owner} revision")
    if "archives" in data and not isinstance(data["archives"], list):
        raise ProjectError(f"{owner}: archives must be a list")
    if "hardware" in data and not isinstance(data["hardware"], str):
        raise ProjectError(f"{owner}: hardware must reference a board manifest")
    if not isinstance(data["config"], dict):
        raise ProjectError(f"{owner}: config must be an object")
    hardware_claims(data, owner)
    test_plan(data["test"], owner)
    abi_properties(data.get("abi", {}), owner)
    for field in ("manifests", "sources", "headers", "include_dirs"):
        strings(data.get(field, []), f"{owner} {field}")
    for field in ("providers", "files"):
        if not isinstance(data.get(field, {}), dict):
            raise ProjectError(f"{owner}: {field} must be an object")
        for key, value in data.get(field, {}).items():
            identifier(key, owner)
            if field == "providers":
                identifier(value, owner)
            elif not isinstance(value, str):
                raise ProjectError(f"{owner}: invalid file reference {key}")
    return doc


class TargetCatalog:
    def __init__(self, inputs, project):
        self.inputs = inputs
        self.root = inputs.roots["platform"] / "hardware/targets"
        self.builtin = {path.stem for path in self.root.glob("*.json")}
        self.external = {}
        for name in sorted(strings(project.get("target_manifests", []), "target_manifests")):
            target = target_declaration(inputs, name, "project", inputs.roots["project"])
            key = target.data["id"]
            if key in self.builtin or key in self.external:
                raise ProjectError(f"{target.key}: duplicate target id {key}")
            self.external[key] = target

    def names(self):
        return sorted(self.builtin | self.external.keys())

    def check(self, name):
        identifier(name, "target")
        if name not in self.builtin and name not in self.external:
            raise ProjectError(f"project: unsupported target {name!r}")

    def get(self, name):
        self.check(name)
        if name in self.external:
            return self.external[name]
        target = target_declaration(self.inputs, f"{name}.json", "platform", self.root)
        if target.data["id"] != name:
            raise ProjectError(f"{target.key}: expected target id {name}")
        return target
