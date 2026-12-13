#!/usr/bin/env python3
"""Compute conservative PR impact without installing SDKs or executing project code."""
import argparse
from collections import defaultdict
import json
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
if not __package__:
    sys.path[:0] = [str(ROOT), str(ROOT / "host/src")]

from engineering.ci.stm32_matrix import TARGETS, read, scenarios
from xplat_engine.catalog.hardware import load_hardware
from xplat_engine.infrastructure.files import encoded, require, sha
from xplat_engine.model.manifest import Inputs
from xplat_engine.model.freertos import KERNEL_FILE
from xplat_engine.model.native_sdk import release_name
from xplat_engine.model.sdk_manifest import read_catalog


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT, stderr=subprocess.PIPE)


def changed_paths(base):
    """Deletions and both sides of a rename must remain visible to the selector."""
    if base and re.fullmatch("[a-f0-9]{40}", base):
        try:
            git("merge-base", "--is-ancestor", base, "HEAD")
            changes = git("diff", "--name-only", "--no-renames", "-z", base, "HEAD")
            return set(changes.decode().split("\0")) - {""}
        except (UnicodeError, subprocess.CalledProcessError):
            pass
    return None


def dependencies(file, document, name):
    """Use every declared input, including alternative providers and test fixture files."""
    paths = {file}
    inputs = Inputs(ROOT, ROOT)

    def source(owner, value):
        path = inputs.reference(value, "project", owner.parent, owner.name)[2]
        paths.add(path)
        return path

    def sources(owner, doc):
        for kind in ("sources", "headers"):
            for path in doc.get(kind, []):
                source(owner, path)
        for path in doc.get("files", {}).values():
            source(owner, path)
        for package in doc.get("archives", []):
            source(owner, package["file"])

    sources(file, document)
    if document.get("source_sdk") and document.get("domain") == "freertos":
        source(file, KERNEL_FILE)
    for value in document.get("cube", {}).get("files", []):
        source(file, value)
    for reference in document.get("manifests", []):
        if reference.startswith("vendor/") and not (file.parent / reference).exists():
            # Offline consumer dependencies are restored from this shared registry lock.
            lock = ROOT / "examples/ecosystem/components.lock"
            require(reference.split("/")[1] in read(lock)["packages"], "unknown external component")
            paths.add(lock)
            continue
        manifest = source(file, reference)
        sources(manifest, read(manifest))
    sources(file, document.get("tests", {}).get(name, {}))
    if "profile" in document:
        source(file, f"@xplat/platform/profiles/{document['profile']}.json")
    return paths


def compatibility():
    """Also compile the common serial consumer against every supported Cube HAL generation."""
    return {"tests/device/serial/project.json": {n for n, t in TARGETS.items() if t["domain"] == "bare"}}


def graph(targets, products):
    """Map physical hardware, code, test inputs and product image consumers to their target IDs."""
    reverse = defaultdict(set)
    consumers = defaultdict(set)
    products_by_target = defaultdict(set)
    for name, (file, target) in targets.items():
        files = dependencies(file, target, name)
        if not target["config"].get("board", "").startswith("native_sim/"):
            inputs = Inputs(ROOT, ROOT)
            load_hardware({}, target, inputs)
            files.update(inputs.paths.values())
        for path in files:
            reverse[path].add(name)
        if name in TARGETS:
            folder = ROOT / "examples/stm32"
            for case, project in scenarios(name, folder):
                consumers[folder / project].add(name)

    # The offset worker also builds both historical G474 Make projects.
    for relative in ("platform/providers/bsp/stm32g474/linker/g474.ld",
                     "platform/providers/bsp/stm32g474/src/startup.c",
                     "examples/hardware/g474-link/Makefile", "examples/hardware/g474-link/restore-kernel.sh",
                     "tests/device/runtime/Makefile"):
        reverse[ROOT / relative].add("g474-cube")

    for project, names in compatibility().items():
        consumers[ROOT / project].update(names)

    for file, product in products.items():
        for image in product["images"]:
            name = image["target"]
            require(name in targets, "unknown product image target")
            products_by_target[name].add(product["id"])
            project = Inputs(ROOT, ROOT).reference(image["project"], "project", file.parent, file.name)[2]
            consumers[project].add(name)
            reverse[file].add(name)

    paths = git("ls-files", "-z", "--", "examples/*.json", "products/*.json", "tests/device/*/*.json").decode().split("\0")
    # Explicit product references are inputs even during local development before git add.
    files = {ROOT / relative for relative in paths if relative} | consumers.keys()
    for file in sorted(files):
        project = read(file)
        if not isinstance(project, dict) or "application" not in project or "manifests" not in project:
            continue
        names = consumers.pop(file, set()) | {project["target"]} | set(project.get("tests", {}))
        require(names <= targets.keys(), f"unknown project target at {file}")
        for name in names:
            for path in dependencies(file, project, name):
                reverse[path].add(name)
    require(not consumers, f"unsupported project(s): {sorted(consumers)}")
    return reverse, products_by_target


def select(changes):
    targets = {}
    for file in sorted((ROOT / "platform/targets").glob("*.json")):
        target = read(file)
        require(target["id"] == file.stem and re.fullmatch("[a-z0-9][a-z0-9.-]*", file.stem),
                f"invalid target identifier in {file}")
        targets[file.stem] = file, target
    products = {file: read(file) for file in sorted((ROOT / "products").glob("*/product.json"))}
    catalog = read_catalog(ROOT)
    reasons, affected, selected_products = [], set(), set()
    if not changes:
        reasons.append("full run, unknown base or empty diff")
    else:
        try:
            reverse, users = graph(targets, products)
            for relative in sorted(changes):
                path = ROOT / relative
                if not path.is_file() or path.is_symlink():
                    reasons.append(f"removed or indirect input {relative}")
                elif path in reverse:
                    affected.update(reverse[path])
                elif not (path.suffix == ".md" and (relative.startswith("docs/") or path.parent == ROOT)):
                    reasons.append(f"unclassified input {relative}")
            for name in affected:
                selected_products.update(users[name])
        except (ValueError, KeyError, TypeError, AttributeError, OSError, subprocess.CalledProcessError) as error:
            reasons.append(f"unresolved dependency: {error}")
    if reasons:
        affected = set(targets)
        selected_products = {product["id"] for product in products.values()}
    # The project-owned replay and the cross-build share the same board SDK job.
    for name in tuple(affected):
        target = targets[name][1]
        if target["config"].get("framework") == "stm32cube":
            peers = [s for s, d in TARGETS.items() if d["board"] == target["board"] and d["domain"] == "bare"
                     and d["source_sdk"]["id"] == target["config"]["sdk"]]
            require(len(peers) == 1, f"{name}: no unambiguous source SDK worker")
            affected.update(peers)
    groups, sdks = defaultdict(list), set()
    for name in sorted(affected):
        target = targets[name][1]
        if name in TARGETS:
            sdk = target["source_sdk"]["id"]
            require(sdk in catalog and catalog[sdk]["adapter"] == "source", f"{name}: invalid source SDK")
            groups[sdk].append(name)
            sdks.add(sdk)
        elif target["config"].get("framework") == "stm32cube":
            sdks.add(target["config"]["sdk"])
        elif target["backend"] == "native":
            sdk = release_name(target["config"])
            require(sdk in catalog, f"{name}: missing native SDK")
            sdks.add(sdk)
            if "runtime" in catalog[sdk]:
                sdks.add(catalog[sdk]["runtime"])
        else:
            require("source_sdk" not in target, f"{name}: missing source SDK matrix runner")
    rows = []
    scheduled_runtime = False
    device_projects = {}
    for path in sorted((ROOT / "tests/device").glob("*/*.json")):
        project = read(path)
        if isinstance(project, dict) and "application" in project and "manifests" in project:
            name = project["target"]
            require(name in TARGETS, f"{path}: no device runner")
            device_projects[str(path.relative_to(ROOT))] = name
    for sdk, names in sorted(groups.items()):
        work = {case: name for name in names for case, _ in scenarios(name, ROOT / "examples/stm32")}
        models = []
        for name in names:
            for case, project in scenarios(name, ROOT / "examples/stm32"):
                if name in read(ROOT / "examples/stm32" / project).get("tests", {}):
                    models.append(case)
        devices = {path: target for path, target in device_projects.items() if target in names}
        for project, supported in compatibility().items():
            for name in supported.intersection(names):
                require(project not in devices or devices[project] == name, "ambiguous compatibility consumer")
                devices[project] = name
        cpu_models = not scheduled_runtime and any(TARGETS[name]["domain"] == "freertos" for name in names)
        scheduled_runtime |= cpu_models
        rows.append(dict(sdk=sdk, targets=names, cases=work, models=models, devices=devices, qemu=cpu_models,
                         digest=sha(encoded(catalog[sdk]))))
    require(TARGETS and (not reasons or rows), "missing STM32 matrix")
    return dict(full=bool(reasons), reasons=reasons, targets=sorted(affected), sdks=sorted(sdks),
                products=sorted(selected_products), matrix=dict(include=rows))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", help="ancestor revision of the tested PR merge, defaults to all")
    parser.add_argument("--github-output", type=Path)
    args = parser.parse_args()
    changes = changed_paths(args.base)
    result = select(changes)
    result.update(revision=git("rev-parse", "HEAD").decode().strip(), base=args.base, changes=sorted(changes or []))
    print(json.dumps(result, indent=2, ensure_ascii=False))
    if args.github_output:
        rows = result["matrix"]["include"]
        with args.github_output.open("a", encoding="utf-8") as stream:
            print("matrix=" + json.dumps(result["matrix"], separators=(",", ":")), file=stream)
            print(f"jobs={len(rows)}", file=stream)
            selected = "stm32-robot-controller" in result["products"]
            print("robot=" + json.dumps(selected), file=stream)


if __name__ == "__main__":
    main()
