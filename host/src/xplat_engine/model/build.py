"""Stable wire identities and validation for a frozen build and linked image."""
from dataclasses import dataclass
import json
from pathlib import Path, PurePosixPath

from xplat_engine.infrastructure.files import file_hash, require
from xplat_engine.model.manifest import unique_keys


IR_FORMAT = "xplat-build-ir-v2"
LOCK_FORMAT = "xplat-build-lock-v3"
IMAGE_FORMAT = "xplat-build-image-v2"
TEST_PROOF = ".xplat-tested-image.json"
OUTPUT_LOCK = ".xplat-build.lock"
GENERATED_METADATA = {"manifest.json", "build-ir.json", "composition.json", "platform.lock",
                      "resources.json", "test-result.json"}


@dataclass(frozen=True)
class BuildRequest:
    """One configure, build, test or package operation selected by a caller."""

    command: str
    out_dir: Path | None = None
    target: str | None = None
    profile: str | None = None
    locked: bool = False


def read_json(path):
    value = json.loads(path.read_bytes(), object_pairs_hook=unique_keys)
    require(isinstance(value, dict), f"expected an object in {path.name}")
    return value


def input_path(key, roots):
    require(isinstance(key, str), "invalid IR input key")
    path = PurePosixPath(key)
    require(len(path.parts) >= 2 and path.parts[0] in roots and
            ".." not in path.parts and key == path.as_posix() and "\\" not in key,
            f"invalid IR input key: {key}")
    root = roots[path.parts[0]]
    resolved = root.joinpath(*path.parts[1:]).resolve()
    require(resolved.is_relative_to(root), f"lock input escapes its root: {key}")
    return resolved


def build_roots(plan, roots):
    """Rebind a source SDK by its signed-off installation identity, never an absolute IR path."""
    spec = plan["build"].get("source_sdk")
    if spec is None:
        return roots
    from xplat_engine.model.native_sdk import source_sdk
    directory, identity = source_sdk(spec["id"], roots["platform"])
    require(spec["schema"] == 1 and spec["identity"] == identity, "source SDK installation drift")
    return dict(roots, sdk=directory.resolve())


def verify_input_digests(inputs, roots, *, staged=False):
    scope = "staged lock input" if staged else "lock input"
    for key, expected in inputs.items():
        path = input_path(key, roots)
        require(path.is_file(), f"missing {scope}: {key}")
        require(file_hash(path) == expected, f"{scope} digest changed: {key}")


def check_budget(plan, usage):
    for check in plan.get("checks", []):
        require(check == "no_heap", f"unknown postlink check: {check}")
        symbols = usage.get("heap_symbols")
        require(isinstance(symbols, list), "backend cannot verify the required no_heap policy")
        require(not symbols, f"no_heap: linked heap symbols: {', '.join(symbols)}")
    for key, limit in plan.get("budget", {}).items():
        require(key in {"flash_bytes", "static_ram_bytes"} and type(limit) is int and limit >= 0,
                f"invalid resource budget: {key}")
        measured = usage.get(key)
        require(type(measured) is int and measured >= 0, f"backend cannot measure required budget {key}")
        require(measured <= limit,
                f"{plan['target']} {key}: measured {measured} bytes exceeds budget {limit}")
