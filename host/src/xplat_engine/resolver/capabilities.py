"""Select one compatible provider for every reachable capability."""
from collections import defaultdict, deque
from graphlib import CycleError, TopologicalSorter

from xplat_engine.model.manifest import ProjectError
from xplat_engine.model.modules import required_contracts
from xplat_engine.model.targets import incompatible_abi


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

def select_modules(project, catalog, allowed, profile, target, abi):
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
