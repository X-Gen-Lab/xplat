"""Resolve one application and execution domain into a portable, deterministic build IR."""
from collections import defaultdict, deque
from graphlib import CycleError, TopologicalSorter
from pathlib import Path, PurePosixPath
import re

from .device_binding import check_descriptors
from .manifest import (Inputs, ProjectError, contracts, fields, identifier, identifiers, release_version,
                       schema, strings)
from .fixture import declaration as fixture_declaration
from .targets import (TargetCatalog, abi_properties, declaration, hardware_claims, incompatible_abi,
                      test_plan)


PROFILES = ("nano", "tiny", "standard", "advanced", "host")
PROJECT_FIELDS = {"schema", "name", "target", "profile", "application", "manifests", "providers"}
MODULE_FIELDS = {"schema", "kind", "id", "version", "sources", "headers", "dependencies",
                 "provides", "requires", "uses"}


def required_contracts(module):
    needed = dict(module["requires"])
    for alias, requirement in module.get("device_requires", {}).items():
        if not isinstance(requirement, dict) or not isinstance(requirement.get("contract"), str):
            raise ProjectError(f"{module['id']}: device {alias} must declare a contract")
        name, sep, version = requirement["contract"].rpartition("@")
        identifier(name, f"{module['id']} device {alias}")
        if not sep or not re.fullmatch(r"[1-9][0-9]*", version):
            raise ProjectError(f"{module['id']}: invalid contract major for {alias}")
        major = int(version)
        if name in needed and needed[name] != major:
            raise ProjectError(f"{module['id']}: conflicting contract majors for {name}")
        needed[name] = major
    return needed


def _catalog(project, target, inputs):
    catalog = {}
    for owner in (project, target):
        for ref in sorted(strings(owner.data.get("manifests", []), f"{owner.key} manifests")):
            module = declaration(inputs, ref, owner.origin, owner.path.parent, f"{owner.key} manifest {ref}")
            data, key = module.data, module.key
            schema(data, MODULE_FIELDS, 2, key,
                   {"include_dirs", "abi", "device_requires", "device_bindings", "hardware_claims", "fixture_inputs"})
            name = data["id"]
            identifier(name, key)
            where = f"{key} ({name})"
            if name in catalog:
                if catalog[name].key == key:
                    continue
                raise ProjectError(f"{where}: duplicate module id already declared by {catalog[name].key}")
            if data["kind"] not in ("component", "provider"):
                raise ProjectError(f"{where}: expected kind component or provider")
            release_version(data["version"], where)
            for field in ("sources", "headers", "include_dirs"):
                strings(data.get(field, []), f"{where} {field}")
            for field in ("dependencies", "uses"):
                identifiers(data[field], f"{where} {field}")
            for field in ("requires", "provides"):
                contracts(data[field], f"{where} {field}")
            hardware_claims(data, where)
            fixture_inputs = data.get("fixture_inputs", {})
            if not isinstance(fixture_inputs, dict):
                raise ProjectError(f"{where}: fixture_inputs must name firmware buffers")
            for symbol, buffer in fixture_inputs.items():
                fields(buffer, {"space", "bytes"}, f"{where} fixture input {symbol}")
                if (not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", symbol) or buffer["space"] != "xdata"
                        or type(buffer["bytes"]) is not int or not 1 <= buffer["bytes"] <= 65536):
                    raise ProjectError(f"{where}: invalid XDATA fixture input {symbol}")
            check_descriptors(data, where)
            abi_properties(data.get("abi", {}), where)
            if not isinstance(data.get("device_requires", {}), dict):
                raise ProjectError(f"{where}: device_requires must map instance aliases to contracts")
            for alias in data.get("device_requires", {}):
                identifier(alias, where)
            required_contracts(data)
            catalog[name] = module
    return catalog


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


def _bind(owner, capability, major, candidates, catalog, pins, allowed, profile, abi):
    names = [pins[capability]] if capability in pins else candidates.get(capability, ())
    eligible = []
    reasons = []
    for name in names:
        module = catalog.get(name)
        if module is None:
            reasons.append(f"{name} is not in the catalog")
            continue
        offered = module.data["provides"].get(capability)
        forbidden = set(module.data["uses"]) - allowed
        abi_error = incompatible_abi(module.data.get("abi", {}), abi)
        if offered != major:
            reasons.append(f"{name} offers {capability}@{offered}" if offered else
                           f"{name} does not provide {capability}")
        elif abi_error:
            reasons.append(f"{name} {abi_error}")
        elif forbidden:
            reasons.append(f"{name} needs {', '.join(sorted(forbidden))} forbidden by profile {profile}")
        else:
            eligible.append(name)
    if len(eligible) == 1:
        return eligible[0]
    if eligible:
        raise ProjectError(f"{owner}: ambiguous {capability}@{major} providers: {', '.join(eligible)}")
    detail = "; ".join(reasons) if reasons else "no provider declared"
    raise ProjectError(f"{owner}: unsatisfied {capability}@{major}: {detail}")


def _select(project, catalog, allowed, profile, target, abi):
    application = project["application"]
    if application not in catalog or catalog[application].data["kind"] != "component":
        raise ProjectError(f"project application {application}: expected a declared component")

    candidates = defaultdict(list)
    for name, module in sorted(catalog.items()):
        for cap in module.data["provides"]:
            candidates[cap].append(name)
    pins = {**target.get("providers", {}), **project["providers"]}
    pending = deque([application])
    discovered = {application}
    edges = {}
    requirements = {}
    bindings = {}
    while pending:
        owner = pending.popleft()
        data = catalog[owner].data
        abi_error = incompatible_abi(data.get("abi", {}), abi)
        if abi_error:
            raise ProjectError(f"{owner}: {abi_error}")
        forbidden = set(data["uses"]) - allowed
        if forbidden:
            raise ProjectError(f"{owner}: {', '.join(sorted(forbidden))} forbidden by profile {profile}")
        deps = set(data["dependencies"])
        for dep in sorted(deps):
            if dep not in catalog or catalog[dep].data["kind"] != "component":
                raise ProjectError(f"{owner}: dependency {dep} must name a declared component")
        for cap, major in sorted(required_contracts(data).items()):
            if cap in requirements:
                first_major, first_owner = requirements[cap]
                if major != first_major:
                    raise ProjectError(f"{owner} requires {cap}@{major}, {first_owner} requires {cap}@{first_major}")
            else:
                requirements[cap] = (major, owner)
                bindings[cap] = _bind(owner, cap, major, candidates, catalog, pins, allowed, profile, abi)
            deps.add(bindings[cap])
        edges[owner] = sorted(deps)
        pending.extend(sorted(deps - discovered))
        discovered.update(deps)

    unused = project["providers"].keys() - bindings.keys()
    if unused:
        raise ProjectError(f"project: provider pins for unrequested capabilities: {', '.join(sorted(unused))}")

    exported = {}
    for owner in sorted(edges):
        for cap, major in sorted(catalog[owner].data["provides"].items()):
            if cap in exported:
                other, other_major = exported[cap]
                raise ProjectError(f"compiled providers collide: {other} exports {cap}@{other_major}, "
                                   f"{owner} exports {cap}@{major}")
            exported[cap] = (owner, major)
    try:
        order = list(TopologicalSorter(edges).static_order())
    except CycleError as error:
        raise ProjectError(f"dependency cycle: {' -> '.join(error.args[1])}") from error
    return order, dict(sorted(bindings.items())), {name: edges[name] for name in order}


def _file_inputs(modules, inputs):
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
                if path.suffix != suffix:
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
        from .devices import load_hardware
        available = load_hardware(project.get("hardware", {}), data, inputs)
    return effective_abi(data.get("abi", {}), available, target.key), available


def effective_abi(declared, hardware, owner):
    """Bind compiler choices to architectural facts. Fixed hardware properties cannot be overridden."""
    abi = {}
    if hardware:
        arch = hardware["architecture"]
        abi.update({k: arch[k] for k in ("c_byte_bits", "endianness", "address_spaces") if k in arch})
        abi.update(arch.get("capabilities", {}))
        abi.update(hardware["core"].get("capabilities", {}))
        for layer in ("architecture", "core", "soc", "part", "board"):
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
    schema(project, PROJECT_FIELDS, 2, project_doc.key, {"target_manifests", "hardware", "tests", "budget"})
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
    catalog = _catalog(project_doc, desc, inputs)
    order, bindings, graph = _select(project, catalog, set(policy["allows"]), profile, target_spec, abi)
    modules = [catalog[name] for name in order]
    files, search, by_manifest = _file_inputs([*modules, desc], inputs)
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
        from .devices import resolve_hardware
        product_hardware = resolve_hardware(project.get("hardware", {}), target_spec,
                                            {m.data["id"]: m.data for m in modules}, inputs, model=hardware, fixture=fixture)
    elif fixture or target_spec.get("hardware_claims") or any(
            m.data.get("device_requires") or m.data.get("hardware_claims") for m in modules):
        raise ProjectError(f"{project_doc.key}: device requirements and resource claims need a hardware package")
    for key in product_hardware["generated"]:
        if not re.fullmatch(r"generated/[A-Za-z0-9_-]+\.[ch]", key):
            raise ProjectError(f"invalid generated file {key}")
        files["headers" if key.endswith(".h") else "sources"].append(key)
        if key.endswith(".h"):
            search.add("generated")
    archives = []
    if target_spec.get("archives"):
        from .archive_inputs import resolve_archives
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
    plan = {"format": "xplat-build-ir-v1", "project_file": project_doc.key, "name": project["name"],
            "application": project["application"], "target": target_spec["id"], "profile": profile,
            "owner": target_spec.get("owner", "platform-owned"),
            "board": target_spec["board"], "revision": target_spec.get("revision"), "domain": target_spec["domain"],
            "image": target_spec["image"], "test": test,
            "abi": abi, "budget": _budget(policy, target_spec, project), "checks": sorted(policy.get("checks", [])),
            "build": {"backend": target_spec["backend"], "config": target_spec["config"], "files": support},
            "modules": order, "module_graph": graph, "packages": packages, "providers": bindings, "archives": archives,
            **files, "include_dirs": sorted(search), **product_hardware,
            "inputs": dict(sorted(inputs.digests.items()))}
    return plan, inputs.paths
