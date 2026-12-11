"""Verify compiler input and object-symbol access against frozen module edges."""


def module_closures(plan):
    closures = {}
    for name in plan.get("modules", ()):
        if name in plan.get("packages", {}):
            visible = {name}
            for dependency in plan["module_graph"][name]:
                visible.update(closures[dependency])
            closures[name] = visible
    return closures

def compiler_inputs(plan, stage):
    """Map each translation unit to the staged files its module may consume."""
    packages = plan.get("packages", {})
    headers = {stage / key for key in plan["headers"]}
    module_headers = {name: {stage / key for key in package["headers"]} for name, package in packages.items()}
    # Board, source-archive and generated headers are target inputs. Component and
    # Provider headers are available only through their frozen dependency edges.
    target_headers = headers.difference(*module_headers.values())
    result = {}
    for name, reachable in module_closures(plan).items():
        visible = target_headers.union(*(module_headers[other] for other in reachable))
        for key in packages[name]["sources"]:
            result[key] = visible | {stage / key}
    for key in plan["sources"]:
        if key not in result:
            result[key] = headers | {stage / key}
    return result

def check_symbol_dependencies(plan, symbols):
    """Require strong references to resolve within the declared module closure."""
    accessible = module_closures(plan)
    owners = {key: name for name, pkg in plan.get("packages", {}).items() for key in pkg["sources"]}
    definitions = {}
    required = []
    for source, symbol, kind in symbols:
        owner = owners.get(source)
        if kind == "U":
            if owner is not None:
                required.append((owner, source, symbol))
        else:
            definitions.setdefault(symbol, set()).add((owner, kind == "weak"))
    for owner, source, symbol in required:
        offering = definitions.get(symbol, ())
        # The target owns startup entry points and can declare overridable hooks.
        if not offering or any(provider is None for provider, _ in offering):
            continue
        strong = {provider for provider, weak in offering if not weak}
        candidates = strong or {provider for provider, _ in offering}
        unrelated = candidates - accessible[owner]
        if unrelated:
            providers = ", ".join(sorted(unrelated))
            raise ValueError(f"{source}: {owner} references {symbol} from {providers} without a dependency")
