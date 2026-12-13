"""Resolve one application and execution domain into a portable, deterministic build IR."""
from pathlib import Path, PurePosixPath
import re

from xplat_engine.catalog.hardware import load_hardware
from xplat_engine.catalog.modules import module_catalog
from xplat_engine.catalog.targets import TargetCatalog
from xplat_engine.model.build import IR_FORMAT
from xplat_engine.model.fixture import declaration as fixture_declaration
from xplat_engine.model.manifest import Inputs, ProjectError, identifier, identifiers, schema, strings
from xplat_engine.model.targets import declaration, incompatible_abi, test_plan
from xplat_engine.resolver.capabilities import select_modules


PROFILES = ("nano", "tiny", "standard", "advanced", "host")
PROJECT_FIELDS = {"schema", "name", "target", "profile", "application", "manifests", "providers"}


def _budget(profile, target, product):
    result = {}
    for owner, fields in (("profile", profile), ("target", target), ("project", product)):
        values = fields.get("budget", {})
        if not isinstance(values, dict) or values.keys() - {"flash_bytes", "static_ram_bytes"}:
            raise ProjectError(f"{owner}: budget must name flash_bytes or static_ram_bytes")
        for key, value in values.items():
            if type(value) is not int or value < 0:
                raise ProjectError(f"{owner}: {key} must be a nonnegative integer")
            result[key] = min(value, result.get(key, value))
    return result


def _read_profile(inputs, profile):
    key, path = inputs.locate("platform", inputs.roots["platform"], f"platform/profiles/{profile}.json", profile)
    data = inputs.document(key, path)
    schema(data, {"schema", "id", "allows"}, 1, key, {"budget", "checks"})
    if data["id"] != profile:
        raise ProjectError(f"{key}: expected profile id {profile}")
    identifiers(data["allows"], f"{key} allows")
    unknown = strings(data.get("checks", []), f"{key} checks") - {"no_heap"}
    if unknown:
        raise ProjectError(f"{key}: unsupported post-link checks {sorted(unknown)}")
    return data


def _file_inputs(modules, inputs, *, native=False):
    files = {"sources": [], "headers": []}
    origins = {"sources": {}, "headers": {}}
    search = set()
    exports = {}
    by_manifest = {}
    for module in modules:
        owners_files = {"sources": [], "headers": []}
        by_manifest[module.key] = owners_files
        data, owner = module.data, module.data["id"]
        dirs = {}
        public_headers = set()
        for directory in data.get("include_dirs", []):
            _, key, path = inputs.reference(directory, module.origin, module.path.parent, owner, directory_ref=True)
            dirs[path] = key
        search.update(dirs.values())
        for field, suffix in (("sources", ".c"), ("headers", ".h")):
            for reference in sorted(data.get(field, [])):
                _, key, path = inputs.reference(reference, module.origin, module.path.parent, owner)
                allowed = ((".c", ".cpp", ".cc", ".cxx") if field == "sources" else (".h", ".hpp", ".hh"))
                if path.suffix not in (allowed if native else (suffix,)):
                    raise ProjectError(f"{owner}: expected {suffix} in {field}, got {reference!r}")
                owners_files[field].append(key)
                if field == "headers":
                    roots = dirs or {path.parent: str(PurePosixPath(key).parent)}
                    names = [path.relative_to(base).as_posix() for base in roots if path.is_relative_to(base)]
                    if not names:
                        raise ProjectError(f"{owner}: header {key} falls outside its include_dirs")
                    search.update(roots.values())
                    public_headers.update(names)
                    for name in names:
                        if name in exports and exports[name] != path:
                            raise ProjectError(f"{owner}: header export {name} collides: {origins[field][exports[name]][1]}, {key}")
                        exports[name] = path
                if path in origins[field]:
                    previous, previous_key = origins[field][path]
                    if field == "sources" or owner == previous:
                        raise ProjectError(f"{owner}: duplicate {field} path {key} also owned by {previous}")
                    if key == previous_key:
                        continue
                origins[field][path] = (owner, key)
                inputs.record(key, path)
                files[field].append(key)
        for abi in data.get("device_bindings", {}).values():
            if abi["header"] not in public_headers:
                raise ProjectError(f"{owner}: {abi['header']} must name a declared provider header export")
    return files, search, by_manifest


def _hardware(project, target, inputs):
    data = target.data
    available = None
    default_board = inputs.roots["platform"] / "platform/hardware/boards" / data["board"] / (data.get("revision", "") + ".json")
    if "hardware" in data:
        origin, board_key, _ = inputs.reference(data["hardware"], target.origin, target.path.parent, target.key)
        rel = board_key.split("/", 1)[1]
        data["hardware"] = ("@xplat/" if origin == "platform" else "") + rel
    if "hardware" in project or "hardware" in data or default_board.is_file():
        available = load_hardware(project.get("hardware", {}), data, inputs)
    abi = effective_abi(data.get("abi", {}), available, target.key)
    if available:
        if default_board.is_file() and ("board" in project.get("hardware", {}) or "hardware" in data):
            # A relocated board may select other routes. Its registered revision
            # cannot acquire a different package by renaming or omitting a layer.
            reference = load_hardware({}, {"board": data["board"], "revision": data["revision"]}, inputs)
            part = reference.get("part", {}).get("id")
            if part and "cmsis_device" in reference["soc"].get("capabilities", {}):
                if available.get("part", {}).get("id") != part:
                    raise ProjectError(f"{target.key}: registered board requires reviewed package {part}")
    return abi, available


def effective_abi(declared, hardware, owner):
    """Bind compiler choices to architectural facts. Fixed hardware properties cannot be overridden."""
    abi = {}
    if hardware:
        arch = hardware["architecture"]
        abi.update({k: arch[k] for k in ("c_byte_bits", "endianness", "address_spaces") if k in arch})
        abi.update(arch.get("capabilities", {}))
        abi.update(hardware["core"].get("capabilities", {}))
        for key, value in hardware.get("soc", {}).get("capabilities", {}).items():
            if key in abi or key.endswith("_id"):
                raise ProjectError(f"{owner}: SoC capability {key} shadows an ABI fact")
            abi[key] = value
        for layer in ("architecture", "core", "soc", "part", "module", "board"):
            if "id" in hardware.get(layer, {}):
                abi[layer + "_id"] = hardware[layer]["id"]
    for key, value in declared.items():
        if key == "endianness" and abi.get(key) == "compiler-defined" and value in ("big", "little"):
            abi[key] = value
        elif key not in abi:
            abi[key] = value
        elif incompatible_abi({key: value}, abi):
            raise ProjectError(f"{owner}: declared ABI {key} disagrees with hardware")
        else:
            abi[key] = value
    return abi


def resolve(project_path, platform_root, *, target=None, profile=None):
    """Return a path-independent IR and the actual files whose hashes it records."""
    path = Path(project_path)
    inputs = Inputs(path.parent.resolve(), Path(platform_root).resolve())
    project_doc = declaration(inputs, path.name, "project", inputs.roots["project"], "project")
    project = project_doc.data
    schema(project, PROJECT_FIELDS, 2, project_doc.key, {"target_manifests", "hardware", "tests", "budget", "esp_idf", "layout", "cube"})
    if not isinstance(project["name"], str) or not re.fullmatch(r"[a-z][a-z0-9-]{0,47}", project["name"]):
        raise ProjectError(f"{project_doc.key}: invalid project name")
    registry = TargetCatalog(inputs, project)
    registry.check(project["target"])
    desc = registry.get(project["target"] if target is None else target)
    target_spec = desc.data
    if project["profile"] not in PROFILES or (profile is not None and profile not in PROFILES):
        raise ProjectError(f"{project_doc.key}: unsupported profile")
    profile = project["profile"] if profile is None else profile
    identifier(project["application"], f"{project_doc.key} application")
    if not isinstance(project["providers"], dict):
        raise ProjectError(f"{project_doc.key}: providers must map capabilities to module ids")
    for cap, provider in project["providers"].items():
        identifier(cap, project_doc.key)
        identifier(provider, project_doc.key)
    choices = project.get("tests", {})
    if not isinstance(choices, dict):
        raise ProjectError(f"{project_doc.key}: tests must map target IDs to executor settings")
    for name, test in choices.items():
        registry.check(name)
        test_plan(test, f"{project_doc.key} test {name}")

    policy = _read_profile(inputs, profile)
    abi, hardware = _hardware(project, desc, inputs)
    catalog = module_catalog(project_doc, desc, inputs)
    order, bindings, graph = select_modules(project, catalog, set(policy["allows"]), profile, target_spec, abi)
    modules = [catalog[name] for name in order]
    files, search, by_manifest = _file_inputs([*modules, desc], inputs, native=target_spec["backend"] == "native" or "source_sdk" in target_spec)
    packages = {m.data["id"]: {"kind": m.data["kind"], "version": m.data["version"],
                               "manifest": m.key, **by_manifest[m.key]} for m in modules}
    support = {}
    for role, ref in sorted(target_spec.get("files", {}).items()):
        _, key, source = inputs.reference(ref, desc.origin, desc.path.parent, desc.key)
        inputs.record(key, source)
        support[role] = key
    test_owner = project_doc if target_spec["id"] in choices else desc
    test = dict(choices.get(target_spec["id"], target_spec["test"]))
    fixture = fixture_declaration(test)
    product_hardware = {"device_bindings": {}, "resource_assignments": [], "initialization": [], "generated": {}}
    if hardware is not None:
        from xplat_engine.resolver.devices import resolve_hardware
        product_hardware = resolve_hardware(project.get("hardware", {}), target_spec,
                                            {m.data["id"]: m.data for m in modules}, inputs, model=hardware,
                                            fixture=fixture, providers=bindings)
        if (target_spec.get("source_sdk", {}).get("adapter") == "stm32cube" or
                "cmsis_device" in abi or abi.get("soc_id", "").startswith("stm32") or
                abi.get("part_id", "").startswith("stm32")):
            from xplat_engine.catalog.stm32 import check_package
            check_package(hardware, inputs)
    elif fixture or target_spec.get("hardware_claims") or any(
            m.data.get("device_requires") or m.data.get("hardware_claims") for m in modules):
        raise ProjectError(f"{project_doc.key}: device requirements and resource claims need a hardware package")
    for key in product_hardware["generated"]:
        if not re.fullmatch(r"generated/[A-Za-z0-9_-]+\.[ch]", key):
            raise ProjectError(f"invalid generated file {key}")
        files["headers" if key.endswith(".h") else "sources"].append(key)
        if key.endswith(".h"):
            search.add("generated")
    if "layout" in project and "source_sdk" not in target_spec:
        raise ProjectError("layout requires a source SDK target")
    sdk = {}
    sdk_requests = {m.data["id"]: m.data["source_sdk"] for m in modules if "source_sdk" in m.data}
    if sdk_requests and "source_sdk" not in target_spec:
        raise ProjectError(f"{sorted(sdk_requests)} require a source SDK target")
    if "source_sdk" in target_spec:
        from xplat_engine.resolver.source_sdk import bind_sdk
        sdk = bind_sdk(desc, project, product_hardware, inputs, files, search, support, packages, sdk_requests)
    archives = []
    if target_spec.get("archives"):
        from xplat_engine.model.archive_inputs import resolve_archives
        result = resolve_archives(target_spec["archives"], desc.origin, desc.path.parent, inputs)
        archives = result["archives"]
        for field in ("sources", "headers"):
            files[field].extend(result[field])
        search.update(result.get("include_dirs", [str(PurePosixPath(k).parent) for k in result["headers"]]))
    if "files" in test:
        if not isinstance(test["files"], dict):
            raise ProjectError(f"{test_owner.key}: test files must map roles to paths")
        test_files = {}
        for role, ref in sorted(test["files"].items()):
            identifier(role, f"{test_owner.key} test file role")
            _, key, source = inputs.reference(ref, test_owner.origin, test_owner.path.parent, test_owner.key)
            inputs.record(key, source)
            test_files[role] = key
        test["files"] = test_files
    plan = {"format": IR_FORMAT, "project_file": project_doc.key, "name": project["name"],
            "application": project["application"], "target": target_spec["id"], "profile": profile,
            "owner": target_spec.get("owner", "platform-owned"),
            "board": target_spec["board"], "revision": target_spec.get("revision"), "domain": target_spec["domain"],
            "image": target_spec["image"], "test": test,
            "abi": abi, "budget": _budget(policy, target_spec, project), "checks": sorted(policy.get("checks", [])),
            "build": {"backend": target_spec["backend"], "config": target_spec["config"], "files": support, **sdk},
            "modules": order, "module_graph": graph, "packages": packages, "providers": bindings, "archives": archives,
            **files, "include_dirs": sorted(search), **product_hardware,
            "inputs": dict(sorted(inputs.digests.items()))}
    from xplat_engine.resolver.cube import resolve_cube
    from xplat_engine.resolver.esp_idf import resolve_idf
    from xplat_engine.resolver.zephyr import resolve_zephyr
    resolve_idf(plan, project_doc, modules, inputs)
    resolve_zephyr(plan, inputs)
    resolve_cube(plan, project_doc, inputs)
    return plan, inputs.paths
