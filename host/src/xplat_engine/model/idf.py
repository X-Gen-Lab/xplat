"""Cross-check cached SDK dependencies against vendor lock and payload identities."""
import hashlib
import json
from pathlib import PurePosixPath
import re

from xplat_engine.infrastructure.files import require
from xplat_engine.model.manifest import fields, read_document, strings
from xplat_engine.model.native_sdk import release_name


def component_name(module):
    return "xp_" + re.sub("[.-]", "_", module)


def dependencies(values, owner):
    names = strings(values, owner)
    for name in names:
        require(re.fullmatch(r"[a-zA-Z][a-zA-Z0-9_-]*", name) and not name.startswith("xp_") and name != "main",
                f"{owner}: invalid or reserved ESP-IDF dependency {name!r}")
    return names


def _hash_object(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _project_requirements(path, lock, rows):
    request = read_document(path)
    metadata = ("version", "targets", "maintainers", "description", "license", "tags", "url",
                "repository", "documentation", "issues", "discussion")
    fields(request, {"dependencies"}, path, metadata)
    require(isinstance(request["dependencies"], dict), "expected a dependency table")
    # IDF serializes declared model fields in definition order and keeps
    # dependency map keys in declaration order. Never sort component names.
    ordered = {"name": "main", **{key: request[key] for key in metadata[:6] if key in request}}
    deps = ordered["dependencies"] = {}
    for key, value in request["dependencies"].items():
        if isinstance(value, dict):
            options = ("version", "public", "registry_url", "require")
            fields(value, {"version"}, key, options[1:])
            value = {field: value[field] for field in options if field in value}
        deps[key] = value
    ordered.update({key: request[key] for key in metadata[6:] if key in request})
    # ManifestManager(path, "main") adds the component name. ProjectRequirements
    # hashes the sorted list of manifest digests. This adapter has one requester.
    manifest = json.dumps(ordered, ensure_ascii=False, separators=(",", ":"))
    require(_hash_object([_hash_object(manifest)]) == lock["manifest_hash"],
            "Component Manager manifest hash mismatch")
    direct = set()
    for name, constraint in request["dependencies"].items():
        full = name if "/" in name or name == "idf" else "espressif/" + name
        require(full in rows and full not in direct and isinstance(rows[full], dict),
                f"unresolved or duplicate direct dependency: {full}")
        direct.add(full)
        if isinstance(constraint, dict):
            fields(constraint, {"version"}, full, {"public", "require", "registry_url"})
            constraint = constraint["version"]
        require(isinstance(constraint, str) and constraint, f"invalid version for {full}")
        if re.fullmatch(r"(?:==|=)?[0-9]+[.][0-9]+[.][0-9]+", constraint):
            require(rows[full].get("version") == constraint.lstrip("="), f"version mismatch for {full}")
    require(strings(lock["direct_dependencies"], path) == direct, "Component Manager direct edges differ")


def _vendor_edges(name, owner, rows):
    require(isinstance(owner, dict) and isinstance(owner.get("dependencies", []), list),
            f"invalid dependency list: {name}")
    edges = {"requires": [], "priv_requires": []}
    for dep in owner.get("dependencies", []):
        fields(dep, {"name", "version", "require"}, name, {"registry_url", "rules", "matches"})
        child = dep["name"]
        require(isinstance(child, str) and child in rows and child != name and
                dep["require"] in ("public", "private") and isinstance(dep["version"], str),
                f"invalid locked dependency for {name}")
        if child != "idf":
            field = "requires" if dep["require"] == "public" else "priv_requires"
            edges[field].append(child.replace("/", "__"))
    return edges


def vendor_solution(path, config, names):
    lock = read_document(path, format_suffix=".yml")
    fields(lock, {"dependencies", "direct_dependencies", "manifest_hash", "target", "version"}, path)
    require(lock["version"] == "2.0.0" and lock["target"] == config["board"] and
            isinstance(lock["manifest_hash"], str) and re.fullmatch("[a-f0-9]{64}", lock["manifest_hash"]),
            "inconsistent Component Manager lock target or schema")
    rows = lock["dependencies"]
    require(isinstance(rows, dict) and "idf" in rows and
            strings(lock["direct_dependencies"], path) <= rows.keys(), "incomplete Component Manager lock")
    _project_requirements(path.parent / "idf_component.yml", lock, rows)
    edges = {key.replace("/", "__"): _vendor_edges(key, dep, rows) for key, dep in rows.items() if key != "idf"}
    idf = rows.pop("idf")
    fields(idf, {"source", "version"}, "idf dependency")
    require(idf["source"] == {"type": "idf"} and f'esp-idf@{idf["version"]}' == release_name(config),
            "SDK version differs from Component Manager lock")
    require(all(re.fullmatch(r"[a-zA-Z0-9_-]+/[a-zA-Z0-9_-]+", key) for key in rows),
            "only registry dependencies are supported")
    solution = {key.replace("/", "__"): row for key, row in rows.items()}
    require(solution.keys() == names.keys() and len(rows) == len(names), "component lock name mismatch")
    for name, row in solution.items():
        if "targets" in row:
            require(config["board"] in strings(row["targets"], name), f"unsupported vendor target for {name}")
    return solution, edges


def verify_metadata(name, row, vendor, edges):
    fields(row, {"component_hash", "files", "licenses", "priv_requires", "requires", "source", "sources",
                 "version", "cmake"}, name)
    fields(vendor, {"component_hash", "source", "version"}, name, {"dependencies", "targets"})
    fields(row["source"], {"type", "registry_url"}, name)
    require(row["source"]["type"] == "service" and isinstance(row["source"]["registry_url"], str)
            and row["source"]["registry_url"].startswith("https://") and isinstance(row["version"], str)
            and all(row[k] == vendor[k] for k in ("version", "source", "component_hash")),
            f"identity differs from Component Manager lock: {name}")
    fields(row["cmake"], {"requires", "priv_requires"}, name)
    for field in ("requires", "priv_requires"):
        observed = dependencies(row["cmake"][field], name)
        require(dependencies(row[field], name) == observed | set(edges[field]),
                f"component declarations differ from {field} graph: {name}")
    files = row["files"]
    require(isinstance(files, dict) and all(isinstance(path, str) and path
            and str(PurePosixPath(path)) == path and not PurePosixPath(path).is_absolute()
            and ".." not in PurePosixPath(path).parts and "\\" not in path for path in files),
            f"invalid registry file inventory: {name}")
    licenses = {path for path in files if PurePosixPath(path).name.upper().startswith(("LICENSE", "COPYING"))}
    require(licenses and strings(row["licenses"], name) == licenses and
            strings(row["sources"], name) | {"CMakeLists.txt", ".component_hash", "CHECKSUMS.json"} <= files.keys(),
            f"incomplete managed component input: {name}")


def verify_registry(folder, row):
    if "idf_component.yml" in row["files"]:
        manifest = read_document(folder / "idf_component.yml")
        require(isinstance(manifest, dict) and manifest.get("version", row["version"]) == row["version"],
                f"registry version differs from component: {folder.name}")
    sums = read_document(folder / "CHECKSUMS.json")
    fields(sums, {"algorithm", "files", "version", "created_at"}, folder)
    require(sums["version"] == "1.0" and sums["algorithm"] == "sha256" and isinstance(sums["files"], list),
            "unsupported registry checksum format")
    checked = {}
    for item in sums["files"]:
        fields(item, {"path", "hash", "size"}, folder)
        path = item["path"]
        require(isinstance(path, str) and path in row["files"] and path not in checked and
                type(item["size"]) is int and item["size"] == (folder / path).stat().st_size,
                f"invalid registry file or size: {path}")
        checked[path] = item["hash"]
    require({k: v for k, v in row["files"].items() if k not in (".component_hash", "CHECKSUMS.json")} == checked,
            f"registry checksums differ: {folder.name}")
    # IDF Component Manager hash_all_files hashes path and lowercase hex digest in sorted path order.
    identity = hashlib.sha256()
    for path, digest in sorted(checked.items()):
        identity.update(path.encode())
        identity.update(digest.encode("ascii"))
    require((folder / ".component_hash").read_text().strip() == row["component_hash"] == identity.hexdigest(),
            f"component identity differs: {folder.name}")
