"""Exclusive resources and shared timer bases, scoped to a board instance."""
from xplat_engine.model.hardware import erase_boundaries, fields, integer, name, obj, require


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


def reserve_window(model, target, claim, windows, at, *, controller=None):
    """Allocate a physical interval. Bus aliases may have different DMA access rights."""
    require("source_sdk" not in target, f"{at}: source SDK windows must come from the linked image layout")
    opts = claim.get("requires")
    fields(opts, ("bank", "offset", "bytes"), ("width", "cache") if controller else ("execute",), at)
    bank = name(opts["bank"], at)
    require(bank in model["memory"], f"{at}: unknown bank {bank}")
    region = model["memory"][bank]
    physical = region.get("alias_of", bank)
    primary = model["memory"][physical]
    domain = target.get("abi", {}).get("security_domain", "nonsecure")
    require(domain in ("secure", "nonsecure") and
            (domain != "secure" or model["core"]["capabilities"].get("trustzone") is True),
            f"{at}: invalid execution security domain")
    for item in (primary, region):
        require(item.get("security", "shared") in (domain, "shared"),
                f"{at}: {domain} access denied to {bank}")
    start = integer(opts["offset"], 0, region["size"] - 1, at + " offset")
    length = integer(opts["bytes"], 1, region["size"] - start, at + " bytes")
    end = start + length
    if controller:
        require(region.get("usage") == "sram" and controller in region.get("dma", []),
                f"{at}: {controller} cannot reach {bank}")
        width = integer(opts.get("width", 1), 1, 4, at + " DMA width")
        require(width in (1, 2, 4), f"{at}: invalid transfer width")
        alignment = width
        if region.get("cacheable"):
            line = integer(model["core"]["capabilities"].get("cache_line_bytes"), 1, 65536, at + " cache line")
            require(not line & (line - 1) and opts.get("cache") == "maintenance",
                    f"{at}: cache maintenance required for {bank}")
            alignment = max(line, width)
        else:
            require("cache" not in opts, f"{at}: no cache policy available for {bank}")
        require((region["origin"] + start) % alignment == length % alignment == 0,
                f"{at}: need {alignment}-byte aligned buffer in {bank}")
    else:
        require(type(opts.get("execute", False)) is bool, f"{at}: expected execute flag")
        if opts.get("execute"):
            require(region.get("executable", region.get("usage") == "flash") is True,
                    f"{at}: cannot execute from {bank}")
        if region.get("usage") == "flash":
            limits = erase_boundaries(primary)
            require(start in limits and end in limits, f"{at}: partition crosses erase boundary in {bank}")
    for other_start, other_end, other in windows.setdefault(physical, []):
        require(end <= other_start or start >= other_end, f"{at}: physical overlap in {physical} with {other}")
    windows[physical].append((start, end, claim["owner"] + " " + claim["resource"]))
    return dict(opts, physical=physical, address=region["origin"] + start)


def irq_options(claim, soc, target, at):
    opts = claim.get("requires")
    fields(opts, ("priority",), ("kernel", "kernel_priority_min"), at)
    bits = integer(soc.get("capabilities", {}).get("nvic_priority_bits"), 1, 8, at + " NVIC priority bits")
    maximum = (1 << bits) - 1
    priority = integer(opts["priority"], 0, maximum, at + " priority")
    require(type(opts.get("kernel", False)) is bool, f"{at}: expected kernel flag")
    if "kernel_priority_min" in opts:
        require(target.get("id") and claim["owner"] == "target." + target["id"],
                f"{at}: only the target sets the kernel priority limit")
        integer(opts["kernel_priority_min"], 1, priority, at + " kernel priority limit")
    return dict(opts)


def check_interrupts(model, allocations, where, target):
    """An IRQ-driven timebase and its IRQ cannot belong to competing runtimes."""
    for name, timer in model["soc"]["timers"].items():
        if "interrupt" not in timer:
            continue
        counter = allocations.get("timer." + name)
        irq = allocations.get(timer["interrupt"])
        if counter and irq:
            require(counter["owner"] == irq["owner"],
                    f"{where} {name} and {timer['interrupt']}: {counter['owner']} conflicts with {irq['owner']}")
    tick = allocations.get("irq.SYSTICK")
    if (tick and tick["owner"] == "runtime.cortex-rtos" and target.get("domain") == "freertos"
            and "source_sdk" in target):
        from xplat_engine.model.freertos import irq_policy
        policy = irq_policy(model["core"]["capabilities"]["cpu"], model["soc"]["capabilities"]["nvic_priority_bits"])
        require(all(k not in tick or tick[k] == v for k, v in policy.items()), "different kernel priority policy")
        tick.update(policy)
    limits = {spec["kernel_priority_min"] for spec in allocations.values() if "kernel_priority_min" in spec}
    require(len(limits) <= 1, f"{where}: conflicting kernel priority limits")
    for resource, spec in allocations.items():
        if spec.get("kernel"):
            require(limits and spec["priority"] >= next(iter(limits)),
                    f"{where} {resource}: {spec['owner']} priority not permitted for kernel calls")
