"""Source target descriptions from the platform or a consumer declaration."""
from xplat_engine.model.manifest import Inputs, ProjectError, identifier, read_object, schema, strings
from xplat_engine.model.targets import abi_properties, declaration, hardware_claims, test_plan


def target_declaration(inputs, name, origin, directory):
    doc = declaration(inputs, name, origin, directory, "target manifest")
    data, owner = doc.data, doc.key
    schema(data, {"schema", "kind", "id", "board", "domain", "image", "backend", "config", "test"},
           1, owner, {"abi", "revision", "hardware", "manifests", "providers", "sources", "headers",
                      "files", "archives", "include_dirs", "budget", "owner", "hardware_claims", "source_sdk"})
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
        self.root = inputs.roots["platform"] / "platform/targets"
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


def list_targets(root, path):
    data = read_object(path) if path else {}
    catalog = TargetCatalog(Inputs(path.parent if path else root, root), data)
    rows = []
    for name in catalog.names():
        data = catalog.get(name).data
        row = {key: data.get(key) for key in ("id", "board", "revision", "domain", "image", "backend")}
        rows.append(dict(row, owner=data.get("owner", "platform-owned")))
    return rows
