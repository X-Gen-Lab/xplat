"""Validate the versioned platform release catalog before selecting an SDK."""
from collections.abc import Mapping
from graphlib import CycleError, TopologicalSorter
import os
from pathlib import Path, PurePosixPath
import re

from xplat_engine.infrastructure.files import require, shipped_root
from xplat_engine.model.manifest import fields, identifier, read_object, release_version, schema, strings


CATALOG = "platform/dependencies/sdk/releases.json"


def _digest(value, where, width=64):
    require(isinstance(value, str) and re.fullmatch(r"[a-f0-9]{%d}" % width, value),
            f"{where}: expected a {width}-digit lower-case digest")


def _source(item, owner):
    _digest(item["commit"], owner, 40)
    require(isinstance(item["source"], str) and re.fullmatch(r"https://[A-Za-z0-9._/-]+", item["source"]),
            f"{owner}: expected an HTTPS source")


def _package(key, package):
    identifier(key, "SDK package")
    fields(package, {"source", "commit", "sha256", "tree_sha256", "paths", "license"}, key, {"version"})
    _source(package, key)
    require(package["source"].endswith("/" + package["commit"]), f"{key}: archive URL must pin the commit")
    if "version" in package:
        release_version(package["version"], key)
    _digest(package["sha256"], key)
    _digest(package["tree_sha256"], key)
    license_info = package["license"]
    fields(license_info, {"file", "sha256", "spdx"}, key)
    _digest(license_info["sha256"], key)
    require(isinstance(license_info["spdx"], str) and license_info["spdx"].strip(), f"{key}: missing license")
    paths = strings(package["paths"], key)
    require(paths, f"{key}: missing SDK paths")
    for path in [*paths, license_info["file"]]:
        require(isinstance(path, str) and path not in {"", "."} and PurePosixPath(path).as_posix() == path and
                not path.startswith("/") and ".." not in PurePosixPath(path).parts and not re.search(r"[:\\\x00-\x1f]", path),
                f"{key}: invalid package path {path!r}")


def _components(name, components, packages):
    require(isinstance(components, dict) and components, f"{name}: empty component graph")
    edges = {}
    for key, item in components.items():
        identifier(key, name)
        fields(item, {"package", "depends"}, f"{name}/{key}")
        identifier(item["package"], name)
        require(item["package"] in packages, f"{name}/{key}: unknown SDK package")
        edges[key] = sorted(strings(item["depends"], key))
        require(set(edges[key]) <= components.keys(), f"{name}/{key}: missing SDK dependency")
    try:
        order = tuple(TopologicalSorter(dict(sorted(edges.items()))).static_order())
    except CycleError as error:
        raise ValueError(f"{name}: cyclic SDK dependency {error.args[1]}") from error
    return {key: dict(packages[components[key]["package"]], depends=edges[key]) for key in order}


def read_catalog(platform=None):
    """Return resolved release identities. Do not read platform files at module import time."""
    if platform is None:
        platform = shipped_root()
        # SDK help and listing must still work when a workspace override is stale.
        if os.getenv("XPLAT_ROOT"):
            selected = Path(os.environ["XPLAT_ROOT"]).expanduser().resolve()
            if (selected / CATALOG).is_file():
                platform = selected
    data = read_object(platform / CATALOG)
    schema(data, {"schema", "packages", "releases"}, 1, CATALOG)
    packages = data["packages"]
    require(isinstance(packages, dict) and isinstance(data["releases"], dict) and data["releases"],
            f"{CATALOG}: expected packages and releases")
    for key, package in packages.items():
        _package(key, package)
    for name, release in data["releases"].items():
        sdk, _, version = name.partition("@")
        identifier(sdk, name)
        release_version(version, name)
        common = {"adapter", "source", "commit", "targets"}
        require(isinstance(release, dict), f"{name}: expected a release")
        adapter = release.get("adapter")
        if adapter == "source":
            fields(release, common | {"components"}, name)
            release["components"] = _components(name, release["components"], packages)
        elif adapter == "esp-idf":
            fields(release, common | {"sha256", "constraints", "constraints_sha256"}, name)
            _digest(release["sha256"], name)
            _digest(release["constraints_sha256"], name)
            identifier(release["constraints"], name)
        elif adapter == "zephyr" and "runtime" in release:
            fields(release, {"adapter", "runtime", "components", "boards"}, name)
            parent = release["runtime"]
            require(isinstance(parent, str), f"{name}: expected a prepared runtime ID")
            base = data["releases"].get(parent)
            require(isinstance(base, dict) and base.get("adapter") == adapter and "runtime" not in base
                    and parent.partition("@")[2] == version, f"{name}: incompatible base SDK {parent}")
            fields(base, common, parent)
            boards = release["boards"]
            require(isinstance(boards, dict) and boards, f"{name}: missing board bindings")
            for board, info in boards.items():
                identifier(board, name)
                fields(info, {"board", "part", "soc", "compatible", "architecture", "cpu", "triple", "macro"}, board)
                for field in ("board", "part", "soc", "architecture", "cpu", "triple"):
                    identifier(info[field], board)
                require(isinstance(info["compatible"], str) and re.fullmatch(r"[a-z0-9,.-]+", info["compatible"])
                        and isinstance(info["macro"], str) and re.fullmatch(r"[a-zA-Z_]\w*", info["macro"]),
                        f"{name}: invalid board binding")
                require(info["triple"] == "arm-none-eabi", f"{name}: unsupported Zephyr compiler target")
            release.update(source=base["source"], commit=base["commit"], targets=sorted(boards),
                           components=_components(name, release["components"], packages))
        elif adapter == "zephyr":
            fields(release, common, name)
        else:
            raise ValueError(f"{name}: unknown SDK adapter {adapter}")
        _source(release, name)
        require(strings(release["targets"], name), f"{name}: empty compatible target set")
    return data["releases"]


class NativeReleases(Mapping):
    """The prepared-runtime catalog consumed by native backends and CI restoration."""

    def __getitem__(self, key):
        release = read_catalog()[key]
        if release["adapter"] == "source":
            raise KeyError(key)
        # Preserve the v0.6 prepared runtime identity. The adapter is selected by SDK ID.
        return {k: v for k, v in release.items() if k != "adapter"}

    def __iter__(self):
        return (name for name, entry in read_catalog().items() if entry["adapter"] != "source")

    def __len__(self):
        return sum(1 for _ in self)
