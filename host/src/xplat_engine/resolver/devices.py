"""Resolve a product's statically selected device instances, resources and initialization."""
from graphlib import CycleError, TopologicalSorter
import re

from xplat_engine.resolver.device_binding import static_initializer, uart_initializer
from xplat_engine.catalog.hardware import check_rule, load_hardware
from xplat_engine.catalog.pinmux import peripheral
from xplat_engine.model.hardware import fields, integer, name, obj, require, scalar, tokens
from xplat_engine.resolver.resource_claims import (
    budget_pool, check_claimants, check_interrupts, irq_options, reserve, reserve_window,
)
from xplat_engine.resolver.fixture import permissions


def matches(value, rule):
    if "values" in rule:
        return any(type(value) is type(choice) and value == choice for choice in rule["values"])
    return type(value) is int and ("min" not in rule or value >= rule["min"]) and (
        "max" not in rule or value <= rule["max"])


def match_requirements(actual, requested, where):
    for key, wanted in obj(requested, where).items():
        require(key in actual, f"{where}: missing parameter {key}")
        if isinstance(wanted, dict):
            check_rule(wanted, where + " " + key)
            ok = matches(actual[key], wanted)
        else:
            require(scalar(wanted), f"{where}: expected scalar or range for {key}")
            ok = type(wanted) is type(actual[key]) and wanted == actual[key]
        require(ok, f"{where}: {key} needs {wanted!r}, offers {actual[key]!r}")


def uart_divisor(params, route, spec, hz, clock, owner):
    require(set(params) == {"baudrate", "data_bits", "parity"} and type(params["baudrate"]) is int
            and params["baudrate"] > 0 and params["data_bits"] == 8 and params["parity"] == "none",
            f"{owner}: expected UART baudrate, data_bits=8 and parity=none")
    require(set(route["pins"]) == {"tx", "rx"}, f"{owner}: UART route needs TX and RX")
    baud = params["baudrate"]
    divider = (hz + baud // 2) // baud
    limits = spec.get("baud_divider", {})
    require(limits and limits["min"] <= divider <= limits["max"]
            and abs(hz - baud * divider) * 1000000 <= limits["tolerance_ppm"] * baud * divider,
            f"{owner}: {clock} at {hz} Hz cannot supply {baud} baud within the declared tolerance")
    return divider


def reserve_route(soc, route, owner, where, allocations, timers):
    instance = route["instance"]
    spec = peripheral(soc, instance, where)
    # A direct GPIO has the same physical name as its only routed pin.
    resources = (instance, *route["pins"].values(), *spec.get("claims", []))
    for resource in dict.fromkeys(resources):
        reserve(where, resource, owner, None, allocations, timers)


def reserve_platform(model, target, where, allocations, timers):
    for resource, owners in model.get("reserved", {}).items():
        reserve(where, resource, "+".join(owners), None, allocations, timers)
        allocations[resource]["policy"] = "reserved"
    soc, board = model["soc"], model["board"]
    # Catalog inspection may only specify board and revision, without a build target.
    catalog_only = set(target) == {"board", "revision"}
    identity = board["id"] if catalog_only else target.get("id")
    pools = soc.get("sdk_pools", {})
    if pools:
        native = (target.get("domain") == target.get("owner") == "native-owned"
                  and target.get("backend") == "native")
        require(catalog_only or native, f"{where}: SDK pools need a native owner, domain and backend")
        for pool, capacity in pools.items():
            reserve(where, pool, "sdk." + name(identity, where), None, allocations, timers)
            allocations[pool].update(policy="dynamic", capacity=capacity)
    if "console" in board:
        reserve_route(soc, board["routes"][board["console"]], "target." + name(identity, where),
                      where, allocations, timers)


def resolve_devices(product, model, modules, where, allocations, timers, providers):
    devices = {}
    soc, board = model["soc"], model["board"]
    for logical, request in sorted(obj(product.get("devices", {}), where + " devices").items()):
        name(logical, where)
        owner = f"{where} {logical}"
        fields(request, ("route", "params"), ("after",), owner)
        route_id = request["route"]
        require(isinstance(route_id, str) and route_id in board["routes"], f"{owner}: unknown route {route_id!r}")
        route = board["routes"][route_id]
        instance = route["instance"]
        spec = peripheral(soc, instance, owner)
        contract = spec["contract"]
        capability, major = contract.rsplit("@", 1)
        # For matrix devices the selected contract provider supplies the static
        # binding ABI. A board's default is not a second provider selection.
        provider = spec.get("provider")
        if "gpio_matrix" in soc and providers is not None:
            provider = providers.get(capability)
        require(provider in modules and modules[provider]["provides"].get(capability) == int(major),
                f"{owner}: {instance} requires reachable provider {provider!r} for {contract}")
        clock = spec["clock"]
        require(clock in model["clocks"], f"{owner}: unknown frequency of {clock}")
        hz = model["clocks"][clock]
        params = obj(request["params"], owner + " params")
        for key, value in params.items():
            require(key in spec["parameters"] and matches(value, spec["parameters"][key]),
                    f"{owner}: {instance} does not support {key}={value!r}")
        if instance in soc["pins"] and params.get("output"):
            require(instance not in soc["gpio_matrix"]["input_only"], f"{owner}: {instance} is input-only")
        # Only the exact board route may take over its hard-wired pads.
        if route_id in board.get("onboard", []):
            for pin in route["pins"].values():
                if allocations[pin].get("policy") == "reserved":
                    del allocations[pin]
        reserve_route(soc, route, logical, where, allocations, timers)
        device = dict(contract=contract, provider=provider, instance=instance, route=route_id,
                      selector=spec["selector"], pins={k: soc["pins"][v] for k, v in route["pins"].items()},
                      function=route["function"], clock=clock, clock_hz=hz, params=params,
                      after=sorted(tokens(request.get("after", []), owner + " after")))
        if "matrix_signals" in route:
            device["matrix_signals"] = sorted(route["matrix_signals"])
        if contract == "device.uart@1":
            device["divisor"] = uart_divisor(params, route, spec, hz, clock, owner)
        else:
            device["binding"] = static_initializer(modules[provider], device, spec, owner)
        devices[logical] = device
    return devices


def bind_aliases(product, modules, devices, where):
    offered = obj(product.get("bindings", {}), where + " bindings")
    needed = {key: module["device_requires"] for key, module in modules.items() if module.get("device_requires")}
    require(offered.keys() == needed.keys(),
            f"{where}: missing or unreachable module bindings {sorted(offered.keys() ^ needed.keys())}")
    used = set()
    for module, declarations in sorted(needed.items()):
        aliases = obj(offered[module], f"{where} {module}")
        obj(declarations, f"{where} {module} device_requires")
        require(aliases.keys() == declarations.keys(), f"{where} {module}: missing or unknown device aliases")
        for alias, declaration in declarations.items():
            logical = aliases[alias]
            at = f"{where} {module}.{alias} -> {logical}"
            name(alias, at)
            fields(declaration, ("contract", "params"), (), at)
            require(isinstance(logical, str) and logical in devices, f"{at}: unknown logical device")
            device = devices[logical]
            require(declaration["contract"] == device["contract"], f"{at}: contract mismatch {device['contract']}")
            match_requirements(device["params"], declaration["params"], at)
            used.add(logical)
    require(devices.keys() == used, f"{where}: unbound devices {sorted(devices.keys() - used)}")
    return offered


def timer_counts(spec, clock_hz, frequency, where):
    integer(frequency, 1, clock_hz, where + " frequency_hz")
    ticks, rem = divmod(clock_hz, frequency)
    require(not rem, f"{where}: clock {clock_hz} cannot generate exact frequency {frequency}")
    maximum = 1 << spec["parameters"]["width_bits"]
    choices = spec["prescalers"]
    if type(choices) is int:
        choices = range(max(1, (ticks + maximum - 1) // maximum), min(choices, ticks) + 1)
    for divider in choices:
        period, rem = divmod(ticks, divider)
        if not rem and period <= maximum:
            return divider, period
    raise ValueError(f"{where}: unavailable divider for {frequency} Hz at {clock_hz} Hz")


def allocate_claims(claims, model, where, allocations, bases, target):
    windows = {}
    soc = model["soc"]
    triggers = {}
    dma_requests = {}
    for claim in claims:
        obj(claim, where + " claim")
        owner = name(claim.get("owner"), where)
        resource = claim.get("resource")
        at = f"{where} {owner} {resource}"
        require(isinstance(resource, str), f"{at}: expected resource id")
        extra = {}
        frequency = None
        if resource in soc.get("sdk_pools", {}):
            budget_pool(where, claim, allocations[resource])
            continue
        if resource.startswith("clock."):
            fields(claim, ("owner", "resource", "frequency_hz"), (), at)
            clock = resource.removeprefix("clock.")
            require(clock in model["clocks"], f"{at}: clock unavailable")
            hz = model["clocks"][clock]
            match_requirements({"frequency_hz": hz}, {"frequency_hz": claim["frequency_hz"]}, at)
            others = allocations.setdefault(resource, {"owners": [], "frequency_hz": hz})["owners"]
            require(owner not in others, f"{at}: duplicate clock claim")
            others.append(owner)
            continue
        if resource.startswith("timer."):
            fields(claim, ("owner", "resource"), ("frequency_hz", "requires"), at)
            parts = resource.split(".")
            spec = soc["timers"].get(parts[1])
            require(spec is not None and (len(parts) == 2 or len(parts) == 3 and parts[2] in spec["channels"]),
                    f"{at}: unknown timer or channel")
            options = dict(spec["parameters"])
            if len(parts) == 3:
                options["complementary"] = parts[2] in spec.get("complementary", [])
                frequency = claim.get("frequency_hz")
                clock = spec["clock"]
                require(clock in model["clocks"], f"{at}: clock {clock} unavailable")
                divider, period = timer_counts(spec, model["clocks"][clock], frequency, at)
                extra = {"prescaler": divider, "period_counts": period, "clock": clock}
            else:
                require("frequency_hz" not in claim, f"{at}: frequency_hz needs a timer channel")
            match_requirements(options, claim.get("requires", {}), at)
        elif resource in soc["dma"]:
            fields(claim, ("owner", "resource", "request"), ("requires",), at)
            request = claim["request"]
            require(isinstance(request, str) and request in soc["dma"][resource]["requests"],
                    f"{at}: unroutable DMA request {request!r}")
            # A peripheral request has a single transfer owner even when
            # the DMAMUX can route it to multiple eligible DMA channels.
            previous = dma_requests.get(request)
            if previous is not None and previous[1] != resource:
                raise ValueError(f"{where} {request}: {previous[0]} on {previous[1]} conflicts with "
                                 f"{owner} on {resource}")
            dma_requests[request] = owner, resource
            extra["request"] = request
            route = soc["dma"][resource]
            if "mux" in route:
                extra.update(mux=route["mux"], selector=soc["dma_mux"][route["mux"]][request])
            if "selector" in route:
                extra["selector"] = route["selector"]
            if "requires" in claim:
                require("controller" in route, f"{at}: no DMA controller declared")
                extra["buffer"] = reserve_window(model, target, claim, windows, at, controller=route["controller"])
        elif resource.startswith("memory."):
            fields(claim, ("owner", "resource", "requires"), (), at)
            name(resource.removeprefix("memory."), at)
            extra["window"] = reserve_window(model, target, claim, windows, at)
        elif resource in soc.get("interrupts", {}) and "requires" in claim:
            fields(claim, ("owner", "resource", "requires"), (), at)
            extra = irq_options(claim, soc, target, at)
        elif resource in soc.get("adc_channels", {}) and "requires" in claim:
            fields(claim, ("owner", "resource", "requires"), (), at)
            opts = claim["requires"]
            fields(opts, ("channel",), (), at)
            channel = integer(opts["channel"], 0, 65535, at + " channel")
            pin = soc["adc_channels"][resource].get(str(channel))
            require(pin in soc["pins"], f"{at}: unavailable ADC channel {channel}")
            reserve(where, pin, owner, None, allocations, bases)
            extra.update(channel=channel, pin=pin)
        elif resource in soc["triggers"]:
            fields(claim, ("owner", "resource", "source"), (), at)
            source = claim["source"]
            require(isinstance(source, str) and source in soc["triggers"][resource]["sources"],
                    f"{at}: unavailable trigger source {source!r}")
            extra["source"] = source
            triggers[resource] = source.rsplit(".", 1)[0]
        else:
            fields(claim, ("owner", "resource"), (), at)
            require(resource in soc["pins"] or resource in soc["peripherals"]
                    or resource in soc.get("controllers", []) or resource in soc.get("interrupts", {}),
                    f"{at}: unknown resource")
        reserve(where, resource, owner, frequency, allocations, bases)
        allocations[resource].update(extra)
    check_interrupts(model, allocations, where, target)
    for sink, parent in triggers.items():
        owner = allocations[sink]["owner"]
        at = f"{where} {owner} {sink}"
        require(parent in bases or parent in allocations, f"{at}: unallocated trigger source {parent}")
        # A channel claim shares its configured base. A whole timer remains exclusive.
        if parent in allocations:
            require(allocations[parent]["owner"] == owner, f"{at}: trigger conflicts with {parent} owner")
        endpoint = soc["triggers"][sink]["sink"]
        require(allocations.get(endpoint, {}).get("owner") == owner,
                f"{at}: unallocated or conflicting trigger sink {endpoint}")
        allocations[sink]["sink"] = endpoint
    for request, (owner, channel) in dma_requests.items():
        endpoint = request.rsplit(".", 1)[0]
        if endpoint not in allocations:
            reserve(where, endpoint, owner, None, allocations, bases)
        require(allocations[endpoint]["owner"] == owner,
                f"{where} {owner} {channel}: DMA {request} conflicts with {allocations[endpoint]['owner']}")
    for resource, cfg in allocations.items():
        if resource.startswith("clock."):
            cfg["owners"].sort()


def symbol(value):
    return re.sub(r"[^a-z0-9]", "_", value)


def generate(devices, bindings, order, where):
    if not devices:
        return {}
    initializers = {key: (device["binding"] if "binding" in device else uart_initializer(device))
                    for key, device in devices.items()}
    includes = sorted({abi["header"] for abi in initializers.values()})
    header = ["#ifndef XP_GENERATED_DEVICES_H", "#define XP_GENERATED_DEVICES_H",
              *(f'#include "{filename}"' for filename in includes)]
    source = ['#include "xp_devices.h"']
    identifiers = set()
    for key, abi in sorted(initializers.items()):
        ident = "xp_device_" + symbol(key)
        require(ident not in identifiers, f"{where}: colliding generated C name {ident}")
        identifiers.add(ident)
        header.append(f"extern const {abi['type']} {ident};")
        values = ", ".join(f"{v}UL" for v in abi["values"])
        source.append(f"const {abi['type']} {ident} = {{{values}}};")
    for module, aliases in sorted(bindings.items()):
        for alias, logical in sorted(aliases.items()):
            ident = "xp_port_" + symbol(module) + "_" + symbol(alias)
            require(ident not in identifiers, f"{where}: colliding generated C name {ident}")
            identifiers.add(ident)
            header.append(f"#define {ident} xp_device_{symbol(logical)}")
    header.extend(["int xp_devices_init(void);", "#endif", ""])
    source.append("int xp_devices_init(void) {")
    for logical in order:
        source.append(f"    if (!{initializers[logical]['init']}(&xp_device_{symbol(logical)})) return 0;")
    source.extend(["    return 1;", "}", ""])
    return {"generated/xp_devices.h": "\n".join(header), "generated/xp_devices.c": "\n".join(source)}


def resolve_hardware(product_hw, target, selected_modules, inputs, *, model=None, fixture=None, providers=None):
    model = model if model is not None else load_hardware(product_hw, target, inputs)
    board = model["board"]
    where = f"{board['id']}@{board['revision']}"
    allocations, timers = {}, {}
    reserve_platform(model, target, where, allocations, timers)
    claims = product_hw.get("claims", [])
    require(isinstance(claims, list), f"{where}: expected resource claims list")
    protected = check_claimants(where, allocations, model, target, selected_modules, product_hw, claims)
    devices = resolve_devices(product_hw, model, selected_modules, where, allocations, timers, providers)
    for logical, device in devices.items():
        clock = allocations.setdefault("clock." + device["clock"], {"owners": [], "frequency_hz": device["clock_hz"]})
        clock["owners"].append(logical)
    bindings = bind_aliases(product_hw, selected_modules, devices, where)
    provider_claims = [dict(claim, owner=owner) for owner, module in sorted(selected_modules.items())
                       for claim in module.get("hardware_claims", [])]
    target_claims = [dict(claim, owner="target." + target["id"]) for claim in target.get("hardware_claims", [])]
    fixture_claims = []
    if fixture:
        collides = fixture["id"] in protected or fixture["id"] in devices or any(
            entry["owner"] == fixture["id"] for entry in claims)
        require(not collides, f"{where}: firmware owner collides with {fixture['id']}")
        fixture_claims = [dict(claim, owner=fixture["id"]) for claim in fixture["claims"]]
        for claim in fixture_claims:
            require(isinstance(claim["resource"], str) and claim["resource"] not in model["soc"].get("sdk_pools", {}),
                    f"{where}: {fixture['id']} cannot claim an SDK pool")
    allocate_claims([*target_claims, *provider_claims, *claims, *fixture_claims], model, where, allocations, timers, target)
    edges = {key: row["after"] for key, row in devices.items()}
    for key, deps in edges.items():
        require(set(deps) <= devices.keys(), f"{where} {key}: unknown init dependencies {sorted(set(deps) - devices.keys())}")
    try:
        order = list(TopologicalSorter(edges).static_order())
    except CycleError as error:
        raise ValueError(f"{where}: initialization cycle {' -> '.join(error.args[1])}") from error
    return {**({"verification": permissions(fixture, allocations, selected_modules)} if fixture else {}),
            "hardware": model, "device_bindings": {"instances": devices, "ports": bindings},
            "resource_assignments": dict(sorted(allocations.items())), "initialization": order,
            "generated": generate(devices, bindings, order, where)}
