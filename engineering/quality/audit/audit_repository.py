#!/usr/bin/env python3
"""Read a clean recovery checkout and record file ownership and witnessed dependencies."""

import argparse
import ast
from collections import Counter, defaultdict
from hashlib import sha256
import importlib
import json
from pathlib import Path, PurePosixPath
import posixpath
import os
import re
import subprocess
import sys
import unittest
from urllib.parse import unquote

from audit_compiler import check_compiler
from audit_graph import import_edges, local_module, strongly_connected


BASELINE = "0ec6385cc63e63ac491b93bfad8d736032773e41"
TEXT_LIMIT = 2_000_000
GENERATED_SUFFIXES = (".elf", ".bin", ".hex", ".ihx", ".map", ".zip", ".whl")
REFERENCES = re.compile(
    r"(?<![A-Za-z0-9_./-])(?:\./)?(?:[A-Za-z0-9_.@-]+/)+[A-Za-z0-9_.@-]+"
)
INCLUDE = re.compile(r'^\s*#\s*include\s*([<"])([^>"]+)[>"]', re.MULTILINE)
MARKDOWN_LINK = re.compile(r"\]\((?:<([^>]+)>|([^\s)]+))")
SCENARIOS = (
    ("examples/communication/project.json", "host", "host"),
    ("examples/communication/project.json", "avr", "tiny"),
    ("examples/communication/project.json", "g474-freertos", "standard"),
    ("examples/hardware/dual-uart/project.json", "g474-bare", "standard"),
    ("examples/8051/project.json", "at89s52", "nano"),
    ("examples/riscv/project.json", "ch32v203", "tiny"),
    ("examples/native/esp32s3/project.json", "esp32s3-idf", "standard"),
    ("examples/native/zephyr/project.json", "zephyr-native", "standard"),
    ("examples/composition/project.json", "host", "host"),
    ("examples/stream-transfer/project.json", "host", "standard"),
)


def git(root, *args):
    return subprocess.check_output(["git", "-C", root, *args])


def load_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def nested_strings(value, field="$"):
    if isinstance(value, str):
        yield field, value
    elif isinstance(value, list):
        for index, item in enumerate(value):
            yield from nested_strings(item, f"{field}[{index}]")
    elif isinstance(value, dict):
        for key, item in value.items():
            if "/" in key:
                yield field + " [key]", key
            yield from nested_strings(item, field + "." + str(key))


def candidate_migration(root, candidate):
    if not candidate:
        return {}, set(), None
    actual = git(root, "rev-parse", "--verify", candidate + "^{commit}").decode().strip()
    members = set(git(root, "ls-tree", "-rz", "--name-only", actual).decode().split("\0")) - {""}
    names = iter(git(root, "diff", "--name-status", "-z", "-M", BASELINE, actual, "--").decode().split("\0"))
    changes = {}
    for disposition in filter(None, names):
        name = next(names)
        if disposition.startswith("R"):
            changes[name] = next(names)
        elif disposition == "D":
            changes[name] = None
    return changes, members, actual


def supplemental_map(path_map, host_map, *overrides_paths):
    physical = load_json(path_map) if path_map else {}
    selected = {}
    if host_map:
        host = load_json(host_map)
        for name, targets in host["paths"].items():
            key = "xplat_engine/" + name
            selected[key] = [host["base"] + target for target in targets]
        for old, new in host["prefixes"].items():
            for key in physical:
                if key.startswith("xplat_engine/" + old):
                    selected.setdefault(key, [host["base"] + new + key.removeprefix("xplat_engine/" + old)])
    for overrides_path in filter(None, overrides_paths):
        overrides = load_json(overrides_path)
        for key, destination in physical.items():
            if destination in overrides:
                selected[key] = overrides[destination]
        for key, destination in overrides.items():
            if key in physical:
                selected[key] = destination
    return physical, selected


def unittest_discovery(root, add):
    def test_cases(suite):
        for item in suite:
            if isinstance(item, unittest.TestSuite):
                yield from test_cases(item)
            else:
                yield item

    records = {}
    for suite in ("tests", "simulation"):
        loader = unittest.TestLoader()
        discovered = loader.discover(str(root / suite))
        tests = []
        for case in test_cases(discovered):
            cls = type(case)
            definition = sys.modules[cls.__module__]
            source_file = getattr(definition, "__file__", None)
            if source_file is None or not Path(source_file).is_relative_to(root):
                continue
            source = Path(source_file).relative_to(root).as_posix()
            add("tools/check.sh", source, "unittest-discovery", suite)
            method = getattr(case, case._testMethodName)
            skipped = bool(getattr(cls, "__unittest_skip__", False) or getattr(method, "__unittest_skip__", False))
            tests.append({"id": case.id(), "path": source, "skip_at_discovery": skipped})
        records[suite] = {"count": len(tests), "tests": tests, "discovery_errors": loader.errors}
    return records


def generate(root, output, options):
    revision = git(root, "rev-parse", "HEAD").decode().strip()
    if revision != BASELINE or git(root, "status", "--porcelain", "--untracked-files=no").strip():
        raise SystemExit(f"audit requires the unmodified recovery baseline {BASELINE}")
    if output.is_relative_to(root):
        raise SystemExit("keep audit outputs outside the recovery checkout")
    output.mkdir(parents=True, exist_ok=True)
    policy = load_json(options.policy)
    physical, target_map = supplemental_map(options.physical_map, options.host_map, options.final_map, options.test_map)
    renamed, candidate_members, candidate_revision = candidate_migration(root, options.candidate)
    paths = {}
    for row in git(root, "ls-tree", "-rz", "HEAD").decode().split("\0"):
        if row:
            info, path = row.split("\t", 1)
            mode, kind, blob = info.split()
            paths[path] = {"git_mode": mode, "git_object": blob, "git_type": kind}
    by_name = defaultdict(list)
    for path in paths:
        by_name[PurePosixPath(path).name].append(path)
    modules = {local_module(path): path for path in paths if path.endswith(".py")}
    locations = {Path(root / path): path for path in paths}
    edges = set()
    unresolved = []
    parse_errors = []
    offers = {}
    historical_formats = {}

    def add(source, destination, kind, evidence):
        if source != destination and source in paths and destination in paths:
            edges.add((source, destination, kind, evidence))

    def candidates(path, value, base="relative-first"):
        value = unquote(value.split("#", 1)[0])
        if value.startswith(("/", "http:", "https:", "mailto:", "file:", "git+")):
            return ()
        if value.startswith("@xplat/"):
            return (value.removeprefix("@xplat/"),)
        local = posixpath.normpath(posixpath.join(posixpath.dirname(path), value))
        top = posixpath.normpath(value)
        return (local, top) if base == "relative-first" else (top, local)

    def candidate_edges(path, value, kind, evidence, base="relative-first"):
        found = next((target for target in candidates(path, value, base) if target in paths), None)
        if found:
            add(path, found, kind, evidence)
        return found

    for path, identifiers in paths.items():
        member = root / path
        data = member.read_bytes()
        identifiers["sha256"] = sha256(data).hexdigest()
        identifiers["size_bytes"] = len(data)
        if len(data) > TEXT_LIMIT or b"\0" in data:
            continue
        try:
            body = data.decode("utf-8")
        except UnicodeError:
            continue
        if path.endswith(".py"):
            try:
                syntax = ast.parse(body)
                import_edges(path, syntax, modules, add)
                offers[path] = {
                    "public_python_definitions": [
                        definition.name for definition in syntax.body
                        if isinstance(definition, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))
                        and not definition.name.startswith("_")
                    ],
                }
            except SyntaxError as error:
                parse_errors.append([path, str(error)])
        if path.endswith((".c", ".h", ".S", ".s", ".cpp")):
            for line in INCLUDE.finditer(body):
                form, name = line.groups()
                local = candidates(path, name)[0] if len(candidates(path, name)) else None
                direct = local in paths and form == '"'
                choices = [local] if direct else by_name.get(PurePosixPath(name).name, [])
                for destination in choices:
                    add(path, destination, "c-include" if direct else "c-include-candidate", line.group(0).strip())
                if not choices:
                    unresolved.append(["c-include", path, name])
        if path.endswith(".md"):
            for match in MARKDOWN_LINK.finditer(body):
                value = match[1] or match[2]
                for dest in candidates(path, value)[:1]:
                    if dest in paths:
                        add(path, dest, "docs-link", value)
                    elif "/" in value and not any(name.startswith(dest + "/") for name in paths):
                        unresolved.append(["docs-link-or-generated", path, value])
        if path.endswith((".json", ".lock")):
            try:
                manifest = json.loads(body)
            except json.JSONDecodeError as error:
                if path.endswith(".json"):
                    parse_errors.append([path, str(error)])
                continue
            for field, value in nested_strings(manifest):
                if "/" not in value and not PurePosixPath(value).suffix:
                    continue
                for dest in candidates(path, value):
                    if dest in paths:
                        add(path, dest, "manifest-reference", f"{field} = {value}")
                        break
                else:
                    if value.startswith("@xplat/"):
                        unresolved.append(["platform-reference", path, f"{field} = {value}"])
            # Used for non-path references in schema 1 target descriptors and product manifests.
            if isinstance(manifest, dict):
                offers[path] = {field: manifest[field] for field in
                                ("kind", "format", "schema", "id", "version", "provides") if field in manifest}
                if path.startswith("evidence/") and isinstance(manifest.get("format"), str):
                    historical_formats[path] = manifest["format"]
            if isinstance(manifest, dict) and manifest.get("kind") == "target" and manifest.get("revision"):
                value = f"hardware/boards/{manifest.get('board')}/{manifest['revision']}.json"
                add(path, value, "hardware-board-selection", "board and revision")
        if path.endswith((".py", ".sh", ".yml", ".yaml", ".cmake")) or member.name in ("Makefile", "CMakeLists.txt"):
            for found in REFERENCES.finditer(body):
                for dest in candidates(path, found[0], "root-first"):
                    if dest in paths:
                        add(path, dest, "literal-path", str(body.count("\n", 0, found.start()) + 1))
                        break
        if path.endswith((".sh", ".yml", ".yaml")) or member.name in ("Makefile", "CMakeLists.txt"):
            # Command reference hints. Shell interpolation and conditional jobs are recorded separately.
            for line_number, line in enumerate(body.splitlines(), 1):
                for found in re.finditer(
                    r"(?:python3?|bash|sh)\s+((?:\./)?[A-Za-z0-9_./-]+?\.(?:sh|py))(?=\s|$)",
                    line,
                ):
                    candidate_edges(path, found[1], "test-or-command-entry", str(line_number), "root-first")
    add("xplat_engine/legacy.py", "xplat.py", "observed-sdk-bridge", ".sdk.xplat loader file")
    add("xplat.py", "tools/locked_targets.py", "observed-sdk-bridge", "lazy legacy .tools import")
    add("tools/locked_targets.py", "xplat.py", "observed-sdk-bridge", "imports parent xplat module")
    sys.path.insert(0, str(root))
    resolver = importlib.import_module("xplat_engine.resolver")
    build_files = set(importlib.import_module("xplat_dist").BUILD_FILES)
    shipped = set((root / "distribution/files.txt").read_text(encoding="utf-8").splitlines())
    sdk_members = importlib.import_module("tools.release_layout").sdk_members
    c_sdk = set(sdk_members(lambda name: (root / name).read_bytes()))
    for path in shipped:
        add("distribution/files.txt", path, "distribution-member", "PEP 517 reviewed source inventory")
    for path in build_files:
        add("xplat_dist.py", path, "distribution-build-input", "BUILD_FILES used by release_tree()")
    for path in c_sdk:
        add("tools/release_layout.py", path, "c-sdk-distribution-member", "sdk_members() on the tracked inventory")
    plans = []
    for project, target, profile in SCENARIOS:
        row = {"project": project, "target": target, "profile": profile}
        try:
            plan, inputs = resolver.resolve(root / project, root, target=target, profile=profile)
        except (OSError, ValueError) as error:
            row["resolve_error"] = str(error).replace(str(root), ".")
        else:
            row.update({key: plan[key] for key in ("modules", "module_graph", "providers", "resource_assignments",
                                                  "device_bindings", "initialization", "test", "sources", "headers",
                                                  "include_dirs", "archives", "inputs", "packages", "hardware")
                        if key in plan})
            row["backend"] = plan["build"]["backend"]
            context = f"{target}/{profile}"
            for key, file in inputs.items():
                add(project, locations.get(file, ""), "resolved-input", context + ": " + key)
            for module, dependencies in plan["module_graph"].items():
                packages = plan["packages"]
                for dependency in dependencies:
                    source = locations[inputs[packages[module]["manifest"]]]
                    dest = locations[inputs[packages[dependency]["manifest"]]]
                    add(source, dest, "resolved-module", f"{project} ({context}): {module} → {dependency}")
            executor = plan["test"]["executor"] or ""
            executor_file = executor.replace("-", "_")
            for group, name in (("backends", row["backend"]), ("executors", executor_file)):
                selected = f"xplat_engine/{group}/{name}.py"
                add(project, selected, f"resolved-{group.removesuffix('s')}", context)
                add("xplat_engine/backends/__init__.py", selected, "builtin-plugin-selection", context)
        plans.append(row)
    product_entry = "examples/robot/product.json"
    read_product = importlib.import_module("xplat_engine.product").load_product
    _, product_rows = read_product(root / product_entry, root)
    for image in product_rows:
        add(product_entry, f"hardware/targets/{image['target']}.json", "product-target", image["id"])
    cwd = Path.cwd()
    try:
        os.chdir(root)
        discovery = unittest_discovery(root, add)
    finally:
        os.chdir(cwd)
    traces = []
    if options.compile_host:
        for project, target, profile in SCENARIOS:
            if target == "host":
                traces.append(check_compiler(root, output, project, target, profile, add))

    reverse = defaultdict(set)
    forward = defaultdict(set)
    python_imports = defaultdict(set)
    for source, dest, kind, _ in edges:
        reverse[dest].add((source, kind))
        forward[source].add((dest, kind))
        if kind in ("python-sdk-bridge", "python-import") and source.startswith("xplat_engine/") and dest.startswith("xplat_engine/"):
            python_imports[source].add(dest)
    claims = defaultdict(list)
    for row in plans:
        for key, pkg in row.get("packages", {}).items():
            for name in (pkg["manifest"], *pkg["sources"], *pkg["headers"]):
                prefix, _, relative = name.partition("/")
                path = relative if prefix == "platform" else posixpath.join(posixpath.dirname(row["project"]), relative)
                if path in paths and key not in claims[path]:
                    claims[path].append(key)

    records = []
    for path, metadata in sorted(paths.items()):
        rule = next((item for item in policy["paths"] if path == item["current"] or
                     (item["current"].endswith("/") and path.startswith(item["current"]))), None)
        if rule is None:
            raise SystemExit(f"unowned tracked path: {path}")
        target = rule["target"]
        suffix = path[len(rule["current"]):]
        if target is not None and target.endswith("/"):
            target += suffix
        disposition = rule["disposition"]
        destination = target if target is not None else path if disposition == "KEEP" else None
        destinations = target_map.get(path, [])
        if isinstance(destinations, str):
            destinations = [destinations]
        destinations = destinations or []
        if destinations:
            destination = destinations[0]
        intended = list(dict.fromkeys(
            name for name in (*destinations, *rule.get("additional_target_paths", ())) if name != destination
        ))
        git_target = renamed.get(path, path if path in candidate_members else None)
        candidates = set(([destination] if destination else []) + intended)
        verified = sorted((candidates | ({git_target} if git_target else set())) & candidate_members)
        generated = (
            path.endswith(GENERATED_SUFFIXES) or path.endswith(("/platform.lock", "/target.lock")) or
            path in historical_formats or
            (path.startswith("evidence/") and path.endswith((".log", ".out", ".svg")))
        )
        third_party = (path.startswith(("licenses/", "packages/cache/")) or
                       path.endswith(("LICENSE.dts2repl", "nucleo-g474re.repl")) or
                       path in {"components/adapters/upstream.lock.json", "ports/g474boot/sources.lock.json"})
        consumers = [{"path": name, "evidence": kind} for name, kind in sorted(reverse.get(path, ()))]
        dependencies = [{"path": name, "evidence": kind} for name, kind in sorted(forward.get(path, ()))]
        ship = path in shipped
        records.append(dict(
            current_path=path, file_type=PurePosixPath(path).suffix or PurePosixPath(path).name,
            subsystem=rule["owner"], duty=rule["duty"], resolved_owners=sorted(claims[path]),
            observed_consumers=consumers, observed_dependencies=dependencies,
            inputs=sorted({item["path"] for item in dependencies}),
            outputs=offers.get(path, {}),
            additional_target_paths=intended,
            physical_migration_path=physical.get(path),
            candidate_recorded_path=git_target,
            candidate_present_paths=verified,
            candidate_revision=candidate_revision,
            release_package={
                "wheel": ship or path in {"VERSION", "distribution/files.txt", "distribution/README.md", "distribution/sdk-README.md"},
                "sdist": ship or path in build_files,
                "c_sdk": path in c_sdk,
                "wheel_path": (path if path.startswith("xplat_engine/") else "xplat_engine/_platform/" + path)
                              if ship or path in {"VERSION", "distribution/files.txt", "distribution/README.md", "distribution/sdk-README.md"} else None,
            },
            historical=rule.get("historical", False),
            archived_revision=BASELINE if disposition == "ARCHIVE" else None,
            generated=generated, third_party=third_party,
            target_path=destination, disposition=disposition, reason=rule["reason"],
            consumer_impact=rule["impact"], verification=rule["verify"], **metadata
        ))
    with (output / "migration-ledger.jsonl").open("w", encoding="utf-8") as stream:
        for row in records:
            stream.write(json.dumps(row, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n")
    graph = {
        "format": "xplat-baseline-dependencies-v1", "revision": revision, "tracked_files": len(paths),
        "edge_direction": "consumer → dependency",
        "edge_counts": Counter(kind for _, _, kind, _ in edges),
        "edges": [{"from": source, "to": dest, "kind": kind, "evidence": proof}
                  for source, dest, kind, proof in sorted(edges)],
        "internal_python_cycles": strongly_connected(python_imports),
        "resolved_plans": plans, "resolved_robot_lab_images": product_rows, "gnu_compiler_traces": traces,
        "unittest_discovery": discovery,
        "unresolved_references": sorted(unresolved), "parse_errors": parse_errors,
        "distribution": {"inventory_count": len(shipped), "c_sdk_count": len(c_sdk), "build_metadata": sorted(build_files),
                         "path_prefixes": Counter(path.partition("/")[0] for path in shipped)},
        "unreferenced_files": sorted(set(paths) - reverse.keys()),
        "unreferenced_executable_source": [
            path for path in sorted(paths) if path.endswith((".py", ".c", ".sh"))
            and not {kind for _, kind in reverse.get(path, ())} -
            {"distribution-member", "distribution-build-input", "c-sdk-distribution-member", "docs-link"}
        ],
        "reported_incomplete_evidence": [
            "Literal paths, include candidates and unresolved paths require manual interpretation.",
            "GNU compiler inputs and nm symbol candidates cover the locally built host scenarios only.",
            "Resolve graphs prove input selection and resource assignment without target execution.",
            "Source scans cannot prove the closure of arbitrary plug-ins or native SDK processes.",
            "File outputs identify declared interfaces when detected; empty does not imply no behavioral outputs.",
            "An unreferenced file may have external or discoverable consumers.",
        ],
    }
    write_json(output / "baseline-dependencies.json", graph)
    summary = {key: graph[key] for key in ("revision", "tracked_files", "edge_counts", "internal_python_cycles", "distribution", "parse_errors")}
    summary["compiler_traces"] = [{k: v for k, v in trace.items() if k != "artifact_resources"} for trace in traces]
    summary["resolved_by_target"] = {f'{row["project"]} ({row["target"]})': row.get("resolve_error", "resolved") for row in plans}
    summary["candidate_revision"] = candidate_revision
    summary["test_discovery"] = {suite: data["count"] for suite, data in discovery.items()}
    summary["dispositions"] = Counter(row["disposition"] for row in records)
    print(json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--policy", type=Path, default=Path(__file__).with_name("migration-policy.json"))
    parser.add_argument("--compile-host", action="store_true", help="build three GNU host projects and record compiler evidence")
    parser.add_argument("--physical-map", type=Path, help="exact baseline-to-physical migration path map")
    parser.add_argument("--host-map", type=Path, help="baseline Host split and moves")
    parser.add_argument("--final-map", type=Path, help="additional map from baseline paths to destination paths")
    parser.add_argument("--test-map", type=Path, help="map from first migration test paths to categorized paths")
    parser.add_argument("--candidate", help="record verified destinations present at this Git commit")
    args = parser.parse_args()
    generate(args.baseline.resolve(), args.output.resolve(), args)


if __name__ == "__main__":
    main()
