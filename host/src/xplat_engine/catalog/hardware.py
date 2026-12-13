"""Read and validate versioned board packages through the resolver's input tracker."""
import re

from xplat_engine.catalog.pinmux import check_matrix, check_route, check_signals, package_constraints
from xplat_engine.model.hardware import definition, fields, integer, name, obj, require, scalar, tokens


def memory_map(soc, board, arch, where, part=None):
    regions = {}
    for table in (soc["memory"], (part or {}).get("memory", {}), board.get("memory", {})):
        for key, region in obj(table, where + " memory").items():
            name(key, where)
            fields(region, ("space", "origin", "size"), ("usage", "alias_of", "dma", "cacheable", "executable", "erase",
                                                             "security", "power_domain"), where + " memory " + key)
            if "power_domain" in region:
                name(region["power_domain"], where + " power domain")
            for attribute in ("cacheable", "executable"):
                require(type(region.get(attribute, False)) is bool, f"{where}: invalid {attribute} on {key}")
            for controller in tokens(region.get("dma", []), where + " DMA controllers"):
                name(controller, where)
            require(region.get("security", "shared") in ("shared", "secure", "nonsecure"),
                    f"{where}: invalid security domain on {key}")
            if "erase" in region:
                require(region.get("usage") == "flash" and isinstance(region["erase"], list) and region["erase"],
                        f"{where}: expected flash erase geometry on {key}")
            require(key not in regions and region["space"] in arch["address_spaces"],
                    f"{where}: duplicate region or unknown address space for {key}")
            require(region.get("usage", "other") in ("flash", "sram", "other"), f"{where}: invalid usage on {key}")
            start = integer(region["origin"], 0, 2**64 - 1, f"{where} {key}.origin")
            length = integer(region["size"], 1, 2**64 - start, f"{where} {key}.size")
            for other, used in regions.items():
                if used["space"] == region["space"]:
                    require(start + length <= used["origin"] or used["origin"] + used["size"] <= start,
                            f"{where}: overlapping memory {other} and {key} in {region['space']}")
            regions[key] = region
    for key, region in regions.items():
        if "alias_of" in region:
            target = region["alias_of"]
            require(isinstance(target, str) and target in regions and target != key,
                    f"{where}: unknown or self-referential memory alias {key}")
            primary = regions[target]
            require("alias_of" not in primary and primary["size"] == region["size"] and
                    "usage" in region and primary.get("usage") == region["usage"],
                    f"{where}: memory alias {key} needs an equally sized primary bank of the same usage")
    for region in regions.values():
        region.setdefault("usage", "other")
    return regions


def check_rule(rule, where):
    obj(rule, where)
    if set(rule) == {"values"}:
        values = rule["values"]
        require(isinstance(values, list) and values and all(scalar(v) for v in values)
                and all(type(v) is type(values[0]) for v in values), f"{where}: expected typed values")
    else:
        fields(rule, (), ("min", "max"), where)
        require(rule and all(type(v) is int for v in rule.values()), f"{where}: expected integer range")
        if "min" in rule and "max" in rule:
            require(rule["min"] <= rule["max"], f"{where}: inverted range")



def indexed(table, prefix, where):
    obj(table, where)
    for resource in table:
        require(isinstance(resource, str) and re.fullmatch(prefix + r"\.[A-Za-z0-9_]+", resource),
                f"{where}: invalid resource {resource!r}")
    return table


def check_soc(soc, board, where, die_pins, die_peripherals):
    clocks = obj(soc["clocks"], where + " clocks")
    for clock, limits in clocks.items():
        name(clock, where)
        fields(limits, ("max_hz",), ("reset_hz",), where + " " + clock)
        integer(limits["max_hz"], 1, 2**32 - 1, where + " " + clock)
        if "reset_hz" in limits:
            integer(limits["reset_hz"], 1, limits["max_hz"], where + " " + clock + " reset_hz")
    for clock, hz in obj(board["clocks"], where + " board clocks").items():
        require(clock in clocks, f"{where}: unknown clock {clock}")
        integer(hz, 1, clocks[clock]["max_hz"], where + " " + clock)
    for pin, selector in indexed(soc["pins"], "gpio", where).items():
        integer(selector, 0, 65535, where + " " + pin)
    require(len(set(soc["pins"].values())) == len(soc["pins"]), f"{where}: duplicate pin selector")
    interrupts = indexed(soc.get("interrupts", {}), "irq", where)
    for key, vector in interrupts.items():
        integer(vector, 0, 65535, where + " " + key)
    require(len(set(interrupts.values())) == len(interrupts), f"{where}: duplicate interrupt selector")
    timer_ids = {"timer." + key for key in obj(soc["timers"], where + " timers")}
    controllers = set(tokens(soc.get("controllers", []), where + " controllers"))
    for adc, channels in indexed(soc.get("adc_channels", {}), "adc", where).items():
        require(adc in controllers and obj(channels, where), f"{where}: unknown ADC or empty channel list")
        for number, pin in channels.items():
            require(re.fullmatch(r"0|[1-9][0-9]*", number) and isinstance(pin, str) and pin in die_pins,
                    f"{where}: invalid {adc} channel {number} or pin")
    muxes = obj(soc.get("dma_mux", {}), where + " DMA selectors")
    for mux, signals in muxes.items():
        name(mux, where)
        require(obj(signals, where), f"{where}: empty DMA mux {mux}")
        for request, selector in signals.items():
            integer(selector, 0, 65535, f"{where} {mux} {request} selector")
        require(len(set(signals.values())) == len(signals), f"{where}: duplicate selector on {mux}")
    for channel, route in indexed(soc["dma"], "dma", where).items():
        fields(route, ("requests",), ("controller", "mux", "selector"), where + " " + channel)
        if "controller" in route:
            name(route["controller"], where)
        if "selector" in route:
            integer(route["selector"], 0, 65535, where + " DMA selector")
        if "mux" in route:
            require(name(route["mux"], where) in muxes and "selector" not in route,
                    f"{where}: unknown or conflicting DMA mux on {channel}")
        requests = tokens(route["requests"], where + " " + channel)
        active = []
        for request in requests:
            endpoint, dot, signal = request.rpartition(".")
            require(dot and re.fullmatch(r"[A-Za-z0-9_]+", signal) and endpoint in die_peripherals | timer_ids | controllers,
                    f"{where} {channel}: unknown DMA request {request}")
            if "mux" in route:
                require(request in muxes[route["mux"]], f"{where}: no DMA selector for {request}")
            if endpoint in soc["peripherals"] or endpoint in timer_ids | controllers:
                active.append(request)
        route["requests"] = active
    for timer, spec in obj(soc["timers"], where).items():
        require(re.fullmatch(r"[A-Za-z0-9_]+", timer), f"{where}: invalid timer {timer}")
        fields(spec, ("channels", "clock", "parameters"), ("prescalers", "divider_owner", "complementary", "interrupt"),
               where + " " + timer)
        if "interrupt" in spec:
            require(isinstance(spec["interrupt"], str) and spec["interrupt"] in interrupts,
                    f"{where}: unknown timer interrupt for {timer}")
        channels = tokens(spec["channels"], where + " " + timer)
        require(all(re.fullmatch(r"[A-Za-z0-9_]+", c) for c in channels)
                and isinstance(spec["clock"], str) and spec["clock"] in clocks, f"{where}: invalid channels or clock for {timer}")
        require(set(tokens(spec.get("complementary", []), where)) <= set(channels),
                f"{where}: unknown complementary channel on {timer}")
        params = obj(spec["parameters"], where)
        require(all(scalar(v) for v in params.values()), f"{where}: invalid timer parameter")
        integer(params.get("width_bits"), 1, 32, where + " timer width_bits")
        if "divider_owner" in spec:
            require(spec["divider_owner"] == "sdk" and not channels and "prescalers" not in spec
                    and soc.get("sdk_pools"), f"{where} {timer}: SDK divider needs a whole SDK-managed timer")
            continue
        require("prescalers" in spec, f"{where} {timer}: missing prescalers")
        presc = spec["prescalers"]
        if isinstance(presc, list):
            require(presc and all(type(n) is int and 1 <= n <= 65536 for n in presc)
                    and presc == sorted(set(presc)), f"{where}: invalid prescalers for {timer}")
        else:
            integer(presc, 1, 65536, where + " prescalers")
    check_matrix(soc, die_pins, where)
    pools = obj(soc.get("sdk_pools", {}), where + " SDK resources")
    for pool, capacity in pools.items():
        require(re.fullmatch(r"(dma|timer|irq|rmt|pcnt)\.[A-Za-z0-9_]+", pool)
                and pool not in timer_ids | soc["dma"].keys() | interrupts.keys() | die_peripherals,
                f"{where}: invalid or overlapping SDK resource pool {pool}")
        integer(capacity, 1, 65535, f"{where} {pool} capacity")
    # Fixed blocks with no signal route or static binding are claim-only resources.
    for block in tokens(soc.get("controllers", []), where + " controllers"):
        require(re.fullmatch(r"[a-z][a-z0-9]*\.[A-Za-z0-9_]+", block)
                and block.partition(".")[0] not in ("gpio", "clock", "timer", "dma", "irq", "trigger")
                and block not in die_peripherals | pools.keys(), f"{where}: invalid or overlapping controller {block}")
    selectors = {}
    for peripheral, spec in obj(soc["peripherals"], where).items():
        require(re.fullmatch(r"[a-z][a-z0-9]*\.[A-Za-z0-9_]+", peripheral) and
                peripheral.partition(".")[0] not in ("gpio", "clock", "timer", "dma", "irq", "trigger"),
                f"{where}: invalid or reserved peripheral resource {peripheral}")
        fields(spec, ("contract", "selector", "clock", "parameters", "pinmux"), ("provider", "baud_divider", "matrix", "claims"),
               where + " " + peripheral)
        require(isinstance(spec["contract"], str) and re.fullmatch(r"[a-z][a-z0-9_.-]*@[1-9][0-9]*", spec["contract"])
                and isinstance(spec["clock"], str) and spec["clock"] in clocks, f"{where}: invalid contract or clock for {peripheral}")
        integer(spec["selector"], 0, 65535, where + " " + peripheral)
        if "provider" in spec:
            name(spec["provider"], where)
        if "provider" in spec or "gpio_matrix" in soc:
            # Matrix device providers are selected per contract by the product.
            namespace = "matrix" if "gpio_matrix" in soc else spec["provider"]
            key = (namespace, spec["contract"], spec["selector"])
            previous = selectors.get(key)
            require(previous is None, f"{where}: {key[0]} selector {key[2]} aliases {previous} and {peripheral}")
            selectors[key] = peripheral
        for signal, options in obj(spec["pinmux"], where + " " + peripheral + " pinmux").items():
            name(signal, where)
            for pin, functions in obj(options, where + " " + signal).items():
                require(pin in die_pins and isinstance(functions, list) and functions and
                        all(type(f) is int and 0 <= f <= 65535 for f in functions) and
                        len(functions) == len(set(functions)), f"{where}: invalid pinmux {peripheral}.{signal} {pin}")
        check_signals(soc, peripheral, spec, where)
        for resource in tokens(spec.get("claims", []), where + " " + peripheral):
            require(resource in interrupts or resource in timer_ids,
                    f"{where}: {peripheral} cannot claim unknown IRQ or timer {resource}")
        if "baud_divider" in spec:
            limits = spec["baud_divider"]
            fields(limits, ("min", "max", "tolerance_ppm"), (), where)
            integer(limits["min"], 1, 65535, where)
            integer(limits["max"], limits["min"], 65535, where)
            integer(limits["tolerance_ppm"], 0, 1000000, where)
        for key, rule in obj(spec["parameters"], where).items():
            name(key, where)
            check_rule(rule, where + " " + key)
    for sink, spec in indexed(soc["triggers"], "trigger", where).items():
        fields(spec, ("sources", "sink"), (), where + " " + sink)
        require(spec["sink"] in soc.get("controllers", []), f"{where}: invalid trigger sink {sink}")
        sources = tokens(spec["sources"], where)
        require(sources and all(isinstance(s, str) and re.fullmatch(r"timer\.[A-Za-z0-9_]+\.[A-Za-z0-9_]+", s)
                                and s.split(".")[1] in soc["timers"] for s in sources), f"{where}: invalid trigger source")
    for key, route in obj(board["routes"], where).items():
        name(key, where)
        check_route(soc, key, route, where)


def apply_extensions(references, inputs, board, soc):
    """Add resources to this exact board revision before applying package pin filters."""
    provenance = {}
    contributors = {}
    for ref in sorted(tokens(references, "hardware.extensions")):
        _, key, path = inputs.reference(ref, "project", inputs.roots["project"], "hardware extension")
        extra = inputs.document(key, path)
        definition(extra, "board-extension", ("board", "revision", "soc"), ("pins", "peripherals", "routes"), key)
        require((extra["board"], extra["revision"], extra["soc"]) == (board["id"], board["revision"], soc["id"]),
                f"{key}: extension board/SoC identity differs from {board['id']}@{board['revision']} / {soc['id']}")
        owner = extra["id"]
        require(owner not in provenance, f"{key}: duplicate extension {owner}")
        require(any(extra.get(table) for table in ("pins", "peripherals", "routes")),
                f"{key}: no additional resources")
        provenance[owner] = key
        if "gpio_matrix" in soc:
            require(not extra.get("pins") and not extra.get("peripherals"),
                    f"{key}: board extension cannot add silicon resources to a GPIO matrix")
        for table, base in (("pins", soc), ("peripherals", soc), ("routes", board)):
            known = obj(base[table], f"{base['id']} {table}")
            for resource, fact in obj(extra.get(table, {}), f"{key} {table}").items():
                source = contributors.get((table, resource), base["id"])
                require(resource not in known, f"{key} {owner}: {table} {resource} already defined by {source}")
                contributors[table, resource] = owner
                known[resource] = fact
    return provenance


def load_hardware(product_hw, target, inputs):
    """Follow board → optional module/part → SoC → core → architecture, recording each original document."""
    fields(product_hw, (), ("board", "devices", "bindings", "claims", "extensions"), "project hardware")
    name(target.get("board"), "hardware target board")
    name(target.get("revision"), "hardware target board revision")
    ref = product_hw.get("board", target.get("hardware"))
    if ref is None:
        ref = f"@xplat/platform/hardware/boards/{target['board']}/{target['revision']}.json"
    require(isinstance(ref, str) and ref, "hardware.board must be a manifest path")
    origin = "project"
    folder = inputs.roots[origin]
    if "hardware" in target and "board" in product_hw:
        _, expected, _ = inputs.reference(target["hardware"], origin, folder, "target hardware")
        _, actual, _ = inputs.reference(ref, origin, folder, "project hardware.board")
        require(actual == expected, f"project board {actual} conflicts with target board {expected}")

    def read(kind, filename, required, optional=()):
        nonlocal folder, origin
        require(isinstance(filename, str), f"{kind}: expected manifest path")
        origin, key, file = inputs.reference(filename, origin, folder, kind)
        doc = inputs.document(key, file)
        definition(doc, kind, required, optional, key)
        folder = file.parent
        return doc

    board = read("board", ref, ("revision", "clocks", "routes"), ("soc", "part", "module", "memory", "storage",
                                                                  "connectors", "reserved", "console", "onboard"))
    where = f"{board['id']}@{board['revision']}"
    require((board["id"], board["revision"]) == (target["board"], target.get("revision")),
            f"board package {where} differs from target {target['board']}@{target.get('revision')}")
    require(len(board.keys() & {"module", "part", "soc"}) == 1,
            f"{where}: board must reference one part or SoC or module")
    module = None
    if "module" in board:
        module = read("module", board["module"], ("part", "pins", "storage", "antenna"), ("reserved", "clocks"))
        # Inherit only clocks physically supplied by the module. Explicit
        # board values remain valid assertions and all clocks face SoC limits.
        clocks = obj(board["clocks"], where + " board clocks")
        for clock, hz in obj(module.get("clocks", {}), where + " module clocks").items():
            integer(hz, 1, 2**32 - 1, f"{where} module clock {clock}")
            actual = clocks.setdefault(clock, hz)
            require(actual == hz, f"{where}: {clock}={actual!r} differs from {module['id']} clock {hz} Hz")
    part = None
    if module or "part" in board:
        part = read("part", (module or board)["part"], ("package", "soc", "memory"), ("pins", "peripherals"))
        require(isinstance(part["package"], str) and part["package"], f"{where}: missing part package")
    soc = read("soc", (part or board)["soc"],
               ("core", "memory", "clocks", "pins", "dma", "timers", "peripherals", "triggers"), ("interrupts", "gpio_matrix", "sdk_pools",
               "capabilities", "controllers", "dma_mux", "adc_channels"))
    core = read("core", soc["core"], ("architecture", "capabilities"))
    arch = read("architecture", core["architecture"],
                ("c_byte_bits", "endianness", "address_spaces", "capabilities"))
    model = {"board": board, "soc": soc, "core": core, "architecture": arch}
    if module:
        model["module"] = module
    if target.get("config", {}).get("framework") == "esp-idf":
        require("gpio_matrix" not in soc or "console" in board, f"{where}: missing ESP-IDF console route")
        require(target["config"].get("board") == soc["id"],
                f"{where}: SDK target {target['config'].get('board')} differs from SoC {soc['id']}")
    for key in tokens(board.get("onboard", []), where + " onboard"):
        require(key in obj(board["routes"], where), f"{where}: missing onboard route {key}")
    if "extensions" in product_hw:
        model["extensions"] = apply_extensions(product_hw["extensions"], inputs, board, soc)
    die_pins = set(obj(soc["pins"], where + " pins"))
    die_peripherals = set(obj(soc["peripherals"], where + " peripherals"))
    if part is not None:
        model["part"] = part
        for key in ("pins", "peripherals"):
            if key in part:
                selected = tokens(part[key], where + " " + key)
                available = obj(soc[key], where + " SoC " + key)
                require(set(selected) <= available.keys(), f"{where}: unknown {key} on {part['id']}")
                soc[key] = {resource: available[resource] for resource in selected}
    integer(arch["c_byte_bits"], 8, 64, where + " c_byte_bits")
    require(arch["endianness"] in ("little", "big", "compiler-defined") and tokens(arch["address_spaces"], where),
            f"{where}: invalid architecture")
    for caps in (arch["capabilities"], core["capabilities"], soc.get("capabilities", {})):
        require(all(scalar(v) for v in obj(caps, where + " capabilities").values()),
                f"{where}: invalid architecture, core or SoC capability")
    model["memory"] = memory_map(soc, board, arch, where, part)
    model["clocks"] = board["clocks"]
    check_soc(soc, board, where, die_pins, die_peripherals)
    package_constraints(model, where)
    return model
