#!/usr/bin/env python3
"""Import pinned external sources into the offline registry and verify signed Universal Boot images."""
import argparse
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
from urllib.request import urlopen

if not __package__:
    checkout = Path(__file__).resolve().parents[2]
    sys.path[:0] = [str(checkout), str(checkout / "host/src")]

from xplat_engine.catalog import registry
from xplat_engine.infrastructure.files import encoded, file_hash, publish, sha
from xplat_engine.model.manifest import ProjectError, fields, identifier, release_version, unique_keys

ROOT = Path(__file__).resolve().parents[2]
LOCK = ROOT / "platform/dependencies/upstream.lock.json"


def require(test, message):
    if not test:
        raise ProjectError(message)


def pinned_source(name, spec, distribute):
    identifier(name, "upstream component")
    fields(spec, {"repository", "commit", "upstream_version", "version", "license", "notice",
                  "files", "module"}, name)
    require(isinstance(spec["repository"], str) and re.fullmatch(r"[\w.-]+/[\w.-]+", spec["repository"])
            and all(part not in {".", ".."} for part in spec["repository"].split("/")), "invalid repository")
    require(isinstance(spec["commit"], str) and re.fullmatch(r"[a-f0-9]{40}", spec["commit"]), "invalid Git commit")
    release_version(spec["version"], name)
    for field in ("upstream_version", "license"):
        require(isinstance(spec[field], str) and spec[field].strip() and spec[field].isprintable(),
                f"{name}: invalid {field}")
    require(not distribute or (spec["license"] != "NOASSERTION" and spec["notice"]),
            f"{name}: no redistribution grant registered ({spec['license']})")
    entries = spec["files"]
    require(isinstance(entries, dict) and entries, f"{name}: missing files")
    if spec["license"] != "NOASSERTION" or spec["notice"] is not None:
        require(isinstance(spec["notice"], str) and spec["notice"] in entries,
                f"{name}: missing pinned license notice")
    registry.validate_paths([*entries, "module.json", "component.json", "source.json", "recipe.json"])
    require(not entries.keys() & {"component.json", "module.json", "source.json", "recipe.json"},
            f"{name}: reserved path")
    for path, item in entries.items():
        fields(item, {"path", "sha256"}, path)
        registry.relpath(item["path"])
        registry.check_digest(item["sha256"], path)
    module = spec["module"]
    if module is not None:
        fields(module, {"sources", "headers", "include_dirs"}, name)
        for group, ext in (("sources", ".c"), ("headers", ".h")):
            values = module[group]
            require(isinstance(values, list) and all(isinstance(v, str) and v in entries and v.endswith(ext)
                    for v in values) and len(set(values)) == len(values), f"{name}: invalid {group}")
        require(isinstance(module["include_dirs"], list), f"{name}: invalid include_dirs")
        for prefix in module["include_dirs"]:
            registry.relpath(prefix)
            require(any(key.startswith(prefix + "/") for key in module["headers"]), f"{name}: empty include root {prefix}")


def source_bytes(spec, entry, checkout):
    if checkout is not None:
        # Read the immutable Git object; worktree edits never enter a published package.
        return subprocess.check_output(["git", "-C", checkout, "cat-file", "blob",
                                        spec["commit"] + ":" + entry["path"]],
                                       env=dict(os.environ, GIT_NO_LAZY_FETCH="1"))
    url = "https://raw.githubusercontent.com/{repository}/{commit}/".format(**spec) + entry["path"]
    with urlopen(url, timeout=30) as download:
        return download.read()


def cache_package(name, spec, cache, checkout=None, *, distribute=False):
    pinned_source(name, spec, distribute)
    with tempfile.TemporaryDirectory() as work:
        root = Path(work)
        for relative, entry in spec["files"].items():
            source = source_bytes(spec, entry, checkout)
            require(sha(source) == entry["sha256"], f"{name}: SHA-256 mismatch for {entry['path']}")
            dest = root / relative
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(source)
        files = [*spec["files"], "source.json"]
        (root / "source.json").write_bytes(encoded({**spec, "patches": []}))
        if spec["module"] is not None:
            module = dict(schema=2, id=name, version=spec["version"], kind="component", dependencies=[],
                          requires={}, provides={}, uses=[], **spec["module"])
            (root / "module.json").write_bytes(encoded(module))
            files.append("module.json")
        registry_manifest = dict(schema=1, id=name, version=spec["version"], requires={}, exclusive_resources=[])
        (root / "component.json").write_bytes(encoded(registry_manifest))
        recipe = dict(schema=1, source=f"https://github.com/{spec['repository']}/tree/{spec['commit']}",
                      license=spec["license"], dependencies={}, manifest="component.json", files={key: key for key in files})
        recipe_path = root / "recipe.json"
        recipe_path.write_bytes(encoded(recipe))
        return registry.publish_release(cache, recipe_path, root)


def verify_image(vendor, image, public_key, output, spec_path=LOCK):
    spec = registry.read_json(spec_path)["packages"]["universalboot.image"]
    pinned_source("universalboot.image", spec, False)
    files = {}
    for name in ("uff_image.py", "VERSION", "pyproject.toml"):
        data = registry.bounded_file(vendor, "universalboot.image/" + name).read_bytes()
        require(sha(data) == spec["files"][name]["sha256"], f"upstream verifier SHA-256 mismatch for {name}")
        files[name] = data
    require(output.resolve() not in (image.resolve(), public_key.resolve(), spec_path.resolve()) and
            not output.resolve().is_relative_to(vendor.resolve()), "receipt aliases an input")
    with tempfile.TemporaryDirectory() as work:
        stage = Path(work)
        checker = stage / "uff_image.py"
        for name, data in files.items():
            (stage / name).write_bytes(data)
        raw = stage / "app.ufi"
        shutil.copyfile(image, raw)
        public = stage / "public.sec1"
        public.write_bytes(public_key.read_bytes())
        result = subprocess.run([sys.executable, "-I", checker, "verify", "--input", raw, "--public", public],
                                cwd=stage, text=True, capture_output=True)
        require(result.returncode == 0, result.stderr.strip() or "upstream UFI1 verifier failed")
        details = json.loads(result.stdout, object_pairs_hook=unique_keys)
        require(details.pop("authenticated", False) is True, "missing authenticated UFI1 result")
        receipt = {"format": "xplat-universal-boot-receipt-v1", "image_sha256": file_hash(raw),
                   "public_key_sha256": file_hash(public), "tools_commit": spec["commit"],
                   "authenticated": True, "manifest": details}
    output.parent.mkdir(parents=True, exist_ok=True)
    publish(output, encoded(receipt))
    return receipt


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    cache = commands.add_parser("cache", help="import sources from exact Git objects or pinned HTTPS URLs")
    cache.add_argument("--registry", type=Path, required=True)
    cache.add_argument("--spec", type=Path, default=LOCK)
    cache.add_argument("--only", action="append", metavar="PACKAGE")
    cache.add_argument("--checkout", action="append", default=[], metavar="PACKAGE=GIT_DIR")
    cache.add_argument("--redistributable", action="store_true", help="require a registered redistribution license")
    verify = commands.add_parser("verify-image", help="authenticate a UFI1 image using the locked upstream verifier")
    verify.add_argument("--vendor", type=Path, required=True)
    verify.add_argument("--image", type=Path, required=True)
    verify.add_argument("--public", type=Path, required=True)
    verify.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        if args.command == "verify-image":
            print(json.dumps(verify_image(args.vendor, args.image, args.public, args.out), sort_keys=True))
            return 0
        lock = registry.read_json(args.spec)
        registry.schema(lock, {"packages"}, "upstream lock")
        specs = lock["packages"]
        require(isinstance(specs, dict) and specs, "upstream lock needs a packages object")
        requested = args.only or list(specs)
        supplied = {}
        for pair in args.checkout:
            name, sep, path = pair.partition("=")
            require(sep and path and name in requested and name not in supplied, f"invalid checkout {pair}")
            supplied[name] = Path(path)
        for name in requested:
            require(name in specs, f"unknown package {name}")
            pinned_source(name, specs[name], args.redistributable)
        for name in requested:
            snapshot = cache_package(name, specs[name], args.registry, supplied.get(name),
                                     distribute=args.redistributable)
            print(f"{name}@{specs[name]['upstream_version']} {specs[name]['commit']} {snapshot}")
        return 0
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        print(f"ecosystem {args.command}: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
