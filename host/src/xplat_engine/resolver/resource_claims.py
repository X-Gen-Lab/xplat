"""Exclusive resources and shared timer bases, scoped to a board instance."""
from xplat_engine.model.hardware import fields, integer, name, obj, require


def check_claimants(where, allocations, model, target, modules, product, claims):
    """Keep device and product identities distinct from pre-existing resource owners."""
    protected = {owner for owners in model.get("reserved", {}).values() for owner in owners}
    protected.update(item["owner"] for item in allocations.values())
    if "id" in target:
        protected.add("target." + target["id"])
    for owner, module in sorted(modules.items()):
        if module.get("hardware_claims"):
            require(owner not in protected, f"{where}: module uses protected owner {owner}")
            protected.add(owner)
    for owner in obj(product.get("devices", {}), where + " devices"):
        require(owner not in protected, f"{where}: logical device uses protected owner {owner}")
    for claim in claims:
        owner = name(obj(claim, where + " claim").get("owner"), where)
        require(owner not in protected, f"{where}: resource claim uses protected owner {owner}")
    return protected


def budget_pool(where, claim, pool):
    """Reserve capacity while leaving physical channel selection to the native SDK."""
    resource, owner = claim["resource"], claim["owner"]
    at = f"{where} {resource}"
    require("requires" in claim, f"{at}: {pool['owner']} manages this pool, conflicts with {owner}")
    fields(claim, ("owner", "resource", "requires"), (), at)
    fields(claim["requires"], ("units",), (), at)
    units = integer(claim["requires"]["units"], 1, pool["capacity"], f"{at} {owner} units")
    requests = pool.setdefault("requests", {})
    require(owner not in requests, f"{at}: duplicate allocation by {owner}")
    requests[owner] = units
    require(sum(requests.values()) <= pool["capacity"],
            f"{at}: capacity {pool['capacity']} exceeded by {sorted(requests.items())}")


def reserve(node, name, owner, frequency, allocations, timer_bases):
    existing = allocations.get(name)
    if existing:
        raise ValueError(f"{node} {name}: {existing['owner']} conflicts with {owner}")
    pieces = name.split(".")
    record = {"owner": owner}
    if pieces[0] == "timer" and len(pieces) == 3:
        require(type(frequency) is int and frequency > 0, f"{node} {name}: expected positive frequency_hz")
        timer = ".".join(pieces[:2])
        if timer in allocations:
            raise ValueError(f"{node} {timer}: {allocations[timer]['owner']} conflicts with {owner}")
        if timer in timer_bases:
            hz, first = timer_bases[timer]
            require(hz == frequency, f"{node} {timer}: {first} needs {hz} Hz, {owner} needs {frequency} Hz")
        else:
            timer_bases[timer] = frequency, owner
        record["frequency_hz"] = frequency
    else:
        require(frequency is None, f"{node} {name}: frequency_hz only applies to timer channels")
        if name in timer_bases:
            raise ValueError(f"{node} {name}: {timer_bases[name][1]} conflicts with {owner}")
    allocations[name] = record
