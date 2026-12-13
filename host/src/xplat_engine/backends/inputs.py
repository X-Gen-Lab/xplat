"""Verify compiler input and object-symbol access against frozen module edges."""


from xplat_engine.model.idf import component_name


def _packages(plan):
    return {**plan.get("packages", {}), **plan.get("esp_idf", {}).get("managed", {})}


def module_closures(plan):
    closures = {}
    for name in plan.get("modules", ()):
        if name in plan.get("packages", {}):
            visible = {name}
            for dependency in plan["module_graph"][name]:
                visible.update(closures[dependency])
            closures[name] = visible
    spec = plan.get("esp_idf", {})
    managed = spec.get("managed", {})
    if managed:
        for name in managed:
            closures[name] = {name}
        for owner, reachable in closures.items():
            key = "main" if owner == plan["application"] else component_name(owner)
            part = managed[owner] if owner in managed else spec["components"][key]
            # Only direct consumers see private edges. Public dependencies can
            # re-export managed headers through any number of component layers.
            pending = list(part["priv_requires"]) + list(part["requires"])
            for module in reachable - {owner}:
                if module not in managed:
                    pending.extend(spec["components"][component_name(module)]["requires"])
            while pending:
                edge = pending.pop()
                if edge in managed and edge not in reachable:
                    reachable.add(edge)
                    pending.extend(managed[edge]["requires"])
    return closures

def compiler_inputs(plan, stage, *, managed_exports=None):
    """Map each translation unit to the staged files its module may consume."""
    packages = _packages(plan)
    headers = {stage / key for key in plan["headers"]}
    module_headers = {name: {stage / key for key in package["headers"]} for name, package in packages.items()}
    # Board, source-archive and generated headers are target inputs. Component and
    # Provider headers are available only through their frozen dependency edges.
    target_headers = headers.difference(*module_headers.values())
    spec = plan.get("esp_idf", {})
    published = {}
    for name, owned in module_headers.items():
        key = "main" if name == plan.get("application") else component_name(name)
        part = spec.get("components", {}).get(key, {})
        private = tuple(stage / path for path in part.get("priv_include_dirs", ()))
        # Even a relative include can cross the component boundary. Exclude every
        # nested private header from direct and transitive consumers.
        exposed = {header for header in owned if not any(root in header.parents for root in private)}
        if managed_exports is not None and name in spec.get("managed", {}):
            exposed = {header for header in exposed if any(root in header.parents for root in managed_exports[name])}
        published[name] = exposed
    closures = module_closures(plan)

    def allowed(name):
        shared = (published[other] for other in closures[name] if other != name)
        visible = target_headers.union(module_headers[name], *shared)
        if "source_sdk" in plan.get("build", {}) and packages[name]["kind"] != "provider":
            visible = {p for p in visible if not p.is_relative_to(stage / "sdk")
                       and not (p.is_relative_to(stage / "generated") and
                                (p.name == "xplat_cube.h" or p.name.endswith("_hal_conf.h")))}
        return visible

    result = {}
    for name in closures:
        visible = allowed(name)
        for key in packages[name]["sources"]:
            result[key] = visible | {stage / key}
    for key in plan["sources"]:
        if key not in result:
            # On IDF generated bindings and board translation units belong to main.
            visible = allowed(plan["application"]) if spec else headers
            result[key] = visible | {stage / key}
    return result

def check_cortex_symbol(plan, owner, symbol):
    """Weak vendor hooks and vector aliases still have one hardware owner."""
    claims = plan["resource_assignments"]
    package = plan["packages"][owner]
    if symbol.endswith("_IRQHandler"):
        irq = "irq." + symbol.removesuffix("_IRQHandler")
        if package["kind"] == "provider" and claims.get(irq, {}).get("owner") == owner:
            return
    elif symbol.startswith(("HAL_", "vApplication")):
        if (plan["domain"] == "freertos" and package["kind"] == "provider" and
                claims.get("irq.SYSTICK", {}).get("owner") == owner and symbol in {
                    "HAL_GetTick", "HAL_InitTick", "HAL_SuspendTick", "HAL_ResumeTick",
                    "vApplicationTickHook", "vApplicationStackOverflowHook"}):
            return
    elif symbol not in {"SystemInit", "SystemCoreClock", "SystemCoreClockUpdate", "__libc_init_array",
                         "g_pfnVectors", "__wrap_main", "__wrap_SystemInit"} and not symbol.endswith("_Handler"):
        return
    raise ValueError(f"{owner}: unauthorized Cortex firmware symbol {symbol}")


def check_symbol_dependencies(plan, symbols):
    """Require strong references to resolve within the declared module closure."""
    accessible = module_closures(plan)
    owners = {key: name for name, pkg in _packages(plan).items() for key in pkg["sources"]}
    definitions = {}
    required = []
    for source, symbol, kind in symbols:
        owner = owners.get(source)
        if kind == "U":
            if owner is not None:
                required.append((owner, source, symbol))
        else:
            if owner is not None and plan.get("build", {}).get("source_sdk", {}).get("adapter") == "stm32cube":
                check_cortex_symbol(plan, owner, symbol)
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
