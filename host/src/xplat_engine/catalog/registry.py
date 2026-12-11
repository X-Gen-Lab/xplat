"""Publish, lock and restore private component sources on an offline Linux host."""
import argparse
from collections import defaultdict
import fcntl
import json
import os
from pathlib import Path
import re
import shutil
import sys
import tempfile


from xplat_engine.infrastructure.files import encoded, publish, sha
from xplat_engine.model.manifest import (
    ProjectError,
    contract_major,
    fields,
    release_version,
    strings,
    unique_keys,
)


def catalog_id(value, place):
    if not isinstance(value, str) or not re.fullmatch(r"[a-z][a-z0-9]*(?:[.-][a-z0-9]+)*", value):
        raise ProjectError(f"invalid {place}: {value!r}")


def schema(data, keys, place):
    fields(data, {"schema", *keys}, place)
    if type(data["schema"]) is not int or data["schema"] != 1:
        raise ProjectError(f"{place}: expected schema 1")


def read_json(path):
    try:
        return json.loads(path.read_bytes(), object_pairs_hook=unique_keys)
    except (ValueError, UnicodeError) as exc:
        raise ProjectError(f"{path}: {exc}") from exc


def relpath(text):
    if not isinstance(text, str) or not all(
        re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9._+-]*", part) for part in text.split("/")
    ):
        raise ProjectError(f"unsafe relative package path: {text!r}")
    return Path(text)


def bounded_file(root, name):
    path = root
    for part in relpath(name).parts:
        path = path / part
        if path.is_symlink():
            raise ProjectError(f"symlink not allowed in package or cache: {path}")
    if not path.is_file():
        raise ProjectError(f"missing regular file {path}")
    return path


def validate_paths(names):
    paths = {relpath(name) for name in names}
    for path in paths:
        if any(parent in paths for parent in path.parents):
            raise ProjectError(f"file and directory collide: {path}")


def dependency_map(deps, owner):
    if not isinstance(deps, dict):
        raise ProjectError(f"{owner}: dependencies must be an object")
    for name, spec in deps.items():
        catalog_id(name, "dependency id")
        if not isinstance(spec, str):
            raise ProjectError(f"{owner}: invalid dependency on {name}")
        release_version(spec.removeprefix("^"), f"{owner}: {name}")


def validate_manifest(data):
    schema(data, {"id", "version", "requires", "exclusive_resources"}, "component.json")
    catalog_id(data["id"], "component id")
    release_version(data["version"], data["id"])
    if not isinstance(data["requires"], dict):
        raise ProjectError("component requires must map capabilities to major versions")
    for cap, major in data["requires"].items():
        catalog_id(cap, "capability")
        contract_major(major, cap)
    for resource in strings(data["exclusive_resources"], "exclusive_resources"):
        catalog_id(resource, "resource")


def validate_record(record, where):
    fields(record, {"source", "license", "dependencies", "files"}, where)
    for key in ("source", "license"):
        value = record[key]
        if not isinstance(value, str) or not value.strip() or not value.isprintable():
            raise ProjectError(f"{where}: provide a printable {key}")
    dependency_map(record["dependencies"], where)
    files = record["files"]
    if not isinstance(files, dict) or "component.json" not in files:
        raise ProjectError(f"{where}: expected component.json in files")
    validate_paths(files)
    for digest in files.values():
        check_digest(digest, where)


def check_digest(value, where):
    if not isinstance(value, str) or not re.fullmatch(r"[0-9a-f]{64}", value):
        raise ProjectError(f"{where}: invalid SHA-256")


def check_index(index):
    schema(index, {"packages"}, "registry index")
    if not isinstance(index["packages"], dict):
        raise ProjectError("registry packages must be an object")
    for name, versions in index["packages"].items():
        catalog_id(name, "component id")
        if not isinstance(versions, dict) or not versions:
            raise ProjectError(f"{name}: expected one or more releases")
        for version, record in versions.items():
            release_version(version, name)
            validate_record(record, f"{name}@{version}")


def immutable(path, data):
    if path.is_symlink():
        raise ProjectError(f"unexpected symlink: {path}")
    if path.exists():
        if not path.is_file() or path.read_bytes() != data:
            raise ProjectError(f"content digest mismatch at {path}")
    else:
        publish(path, data)


def publish_release(registry, recipe_path, source_dir):
    recipe = read_json(recipe_path)
    schema(recipe, {"source", "license", "dependencies", "manifest", "files"}, "release recipe")
    base = (source_dir or recipe_path.parent).resolve()
    if not isinstance(recipe["files"], dict) or "component.json" in recipe["files"]:
        raise ProjectError("files must map package paths to source paths; component.json is reserved")
    inputs = {"component.json": recipe["manifest"], **recipe["files"]}
    validate_paths(inputs)
    data = {name: bounded_file(base, path).read_bytes() for name, path in inputs.items()}
    manifest = json.loads(data["component.json"], object_pairs_hook=unique_keys)
    validate_manifest(manifest)
    name, version = manifest["id"], manifest["version"]
    record = {key: recipe[key] for key in ("source", "license", "dependencies")}
    record["files"] = {path: sha(contents) for path, contents in data.items()}
    validate_record(record, f"{name}@{version}")
    registry.mkdir(parents=True, exist_ok=True)
    if (registry / ".publish.lock").is_symlink():
        raise ProjectError("unexpected symlink in registry writer lock")
    # Serialize all writers on this local filesystem. Readers open immutable snapshots.
    with (registry / ".publish.lock").open("a+b") as guard:
        fcntl.flock(guard, fcntl.LOCK_EX)
        for directory in ("objects", "snapshots"):
            folder = registry / directory
            if folder.is_symlink():
                raise ProjectError(f"unexpected symlink: {folder}")
            folder.mkdir(exist_ok=True)
        active = registry / "index.json"
        index = (read_json(bounded_file(registry, "index.json"))
                 if active.exists() else {"schema": 1, "packages": {}})
        check_index(index)
        versions = index["packages"].setdefault(name, {})
        if version in versions and versions[version] != record:
            raise ProjectError(f"immutable {name}@{version}: existing source "
                               f"{versions[version]['source']}, proposed {record['source']}")
        for path, contents in data.items():
            try:
                immutable(registry / "objects" / record["files"][path], contents)
            except ProjectError as exc:
                raise ProjectError(f"{name}@{version} from {record['source']}: {exc}") from exc
        versions[version] = record
        raw = encoded(index)
        immutable(registry / "snapshots" / (sha(raw) + ".json"), raw)
        publish(active, raw)
    return sha(raw)


def version_tuple(value):
    return tuple(map(int, value.split(".")))


def matches(version, spec):
    if not spec.startswith("^"):
        return version == spec
    minimum = version_tuple(spec[1:])
    actual = version_tuple(version)
    # A caret allows updates to the right of the leftmost nonzero component.
    pivot = next((i for i, number in enumerate(minimum) if number), 2)
    return actual >= minimum and actual[:pivot + 1] == minimum[:pivot + 1]


class Unsatisfied(ProjectError):
    """A different release of a previously selected dependency might satisfy this."""


def check_cycles(records):
    checked = set()
    stack = []

    def visit(name):
        if name in checked:
            return
        if name in stack:
            raise Unsatisfied("package cycle: " + " -> ".join(stack + [name]))
        stack.append(name)
        for child in records[name]["dependencies"]:
            visit(child)
        stack.pop()
        checked.add(name)

    for name in records:
        visit(name)


def resolve(index, request, snapshot):
    schema(request, {"name", "dependencies"}, "registry request")
    catalog_id(request["name"], "requester id")
    dependency_map(request["dependencies"], request["name"])
    if not request["dependencies"]:
        raise ProjectError("registry request has no components")
    packages = index["packages"]
    steps = 0

    def search(selected):
        nonlocal steps
        steps += 1
        if steps > 10000 or len(selected) > 128:
            raise ProjectError("resolution limit exceeded; pin versions or split the request")
        needs = defaultdict(list)
        for name, spec in request["dependencies"].items():
            needs[name].append((request["name"], spec))
        records = {name: packages[name][version] for name, version in selected.items()}
        for name, record in records.items():
            owner = f"{name}@{selected[name]} from {record['source']}"
            for dep, spec in record["dependencies"].items():
                needs[dep].append((owner, spec))
        # Resolve direct requests first so diagnostics can show multiple requesters.
        order = sorted(needs, key=lambda n: (n not in request["dependencies"], n))
        pending = None
        for name in order:
            choices = (sorted(packages.get(name, {}), key=version_tuple, reverse=True)
                       if name not in selected else [selected[name]])
            compatible = [v for v in choices if all(matches(v, spec) for _, spec in needs[name])]
            if not compatible:
                reason = ", ".join(f"{owner} requires {spec}" for owner, spec in needs[name])
                available = ", ".join(f"{v} from {rec['source']}"
                                      for v, rec in packages.get(name, {}).items()) or "none"
                raise Unsatisfied(f"{request['name']}: cannot resolve {name}: {reason}; "
                                  f"available at snapshot {snapshot}: {available}")
            if pending is None and name not in selected:
                pending = (name, compatible)
        if pending is None:
            check_cycles(records)
            return selected
        name, choices = pending
        for version in choices:
            try:
                return search({**selected, name: version})
            except Unsatisfied as error:
                last = error
        raise last

    try:
        selected = search({})
    except Unsatisfied as exc:
        raise ProjectError(f"request {request['name']} at {snapshot}: {exc}") from exc
    locked = {}
    for name, version in selected.items():
        rec = packages[name][version]
        locked[name] = {"version": version, "source": rec["source"],
                        "release_sha256": sha(encoded(rec))}
    return {"schema": 1, "request": request, "snapshot_sha256": snapshot, "packages": locked}


def load_snapshot(registry, digest):
    check_digest(digest, "snapshot")
    path = bounded_file(registry, "snapshots/" + digest + ".json")
    raw = path.read_bytes()
    if sha(raw) != digest:
        raise ProjectError(f"snapshot digest mismatch at {path}")
    index = json.loads(raw, object_pairs_hook=unique_keys)
    check_index(index)
    return index


def materialize(registry, index, lock, dest=None):
    for name, selected in lock["packages"].items():
        version = selected["version"]
        record = index["packages"][name][version]
        for path, digest in record["files"].items():
            where = f"{lock['request']['name']}: {name}@{version} from {record['source']}, {path}"
            try:
                data = bounded_file(registry, "objects/" + digest).read_bytes()
                if sha(data) != digest:
                    raise ProjectError(f"cache SHA-256 mismatch, expected {digest}")
                if path == "component.json":
                    manifest = json.loads(data, object_pairs_hook=unique_keys)
                    validate_manifest(manifest)
                    if (manifest["id"], manifest["version"]) != (name, version):
                        raise ProjectError("cached component identity mismatch")
                if dest is not None:
                    output = dest / name / path
                    output.parent.mkdir(parents=True, exist_ok=True)
                    output.write_bytes(data)
            except (ValueError, OSError) as exc:
                raise ProjectError(f"{where}: {exc}") from exc


def lock_request(registry, request_path, output):
    target = output.resolve()
    managed = [registry / name for name in ("index.json", "objects", "snapshots", ".publish.lock")]
    if target == request_path.resolve() or any(target.is_relative_to(p.resolve()) for p in managed):
        raise ProjectError(f"lock output overlaps an authoritative input: {output}")
    request = read_json(request_path)
    try:
        current = bounded_file(registry, "index.json").read_bytes()
        snapshot = sha(current)
        index = load_snapshot(registry, snapshot)
        locked = resolve(index, request, snapshot)
        materialize(registry, index, locked)
    except (OSError, ValueError) as exc:
        raise ProjectError(f"request file {request_path}, registry {registry}: {exc}") from exc
    output.parent.mkdir(parents=True, exist_ok=True)
    publish(output, encoded(locked))
    return snapshot


def restore(registry, lock_path, dest):
    locked = read_json(lock_path)
    schema(locked, {"request", "snapshot_sha256", "packages"}, "component lock")
    try:
        snapshot = locked["snapshot_sha256"]
        index = load_snapshot(registry, snapshot)
        if resolve(index, locked["request"], snapshot) != locked:
            raise ProjectError("locked selections differ from the pinned request and snapshot")
        if dest.is_symlink() or (dest.exists() and (not dest.is_dir() or any(dest.iterdir()))):
            raise ProjectError(f"restore destination must be absent or empty: {dest}")
        dest.parent.mkdir(parents=True, exist_ok=True)
        temp = Path(tempfile.mkdtemp(prefix=".xplat-restore-", dir=dest.parent))
        try:
            materialize(registry, index, locked, temp)
            os.rename(temp, dest)
        finally:
            shutil.rmtree(temp, ignore_errors=True)
    except (OSError, ValueError) as exc:
        owner = locked["request"].get("name", "?") if isinstance(locked["request"], dict) else "?"
        raise ProjectError(f"request {owner}, lock {lock_path}, registry {registry}: {exc}") from exc
    return snapshot


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    publish_parser = actions.add_parser("publish", help="publish one immutable local release")
    publish_parser.add_argument("--recipe", type=Path, required=True)
    publish_parser.add_argument("--source-dir", type=Path, help="source root (default: recipe directory)")
    lock_parser = actions.add_parser("lock", help="resolve a request and check its full cache")
    lock_parser.add_argument("--request", type=Path, required=True)
    lock_parser.add_argument("--lock", type=Path, required=True)
    restore_parser = actions.add_parser("restore", help="restore using only the lock and immutable cache")
    restore_parser.add_argument("--lock", type=Path, required=True)
    restore_parser.add_argument("--dest", type=Path, required=True)
    for sub in (publish_parser, lock_parser, restore_parser):
        sub.add_argument("--registry", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        if args.action == "publish":
            result = publish_release(args.registry, args.recipe, args.source_dir)
        elif args.action == "lock":
            result = lock_request(args.registry, args.request, args.lock)
        else:
            result = restore(args.registry, args.lock, args.dest)
    except (OSError, ValueError) as exc:
        print(f"registry {args.action}: {exc}", file=sys.stderr)
        return 1
    print(f"{args.action} OK, snapshot SHA-256 {result}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
