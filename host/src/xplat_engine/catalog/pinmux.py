"""Package exposure, pin restrictions and signal routing for GPIO matrices."""
import re

from xplat_engine.model.hardware import fields, integer, name, obj, require, tokens


def _pins(value, available, where):
    selected = tokens(value, where)
    unknown = set(selected) - set(available)
    require(not unknown, f"{where}: unknown pins {sorted(unknown)}")
    return set(selected)


def check_matrix(soc, die_pins, where):
    matrix = soc.get("gpio_matrix")
    if matrix is None:
        return
    fields(matrix, ("function", "input_only", "strapping", "io"), ("usb_serial_jtag",), where + " GPIO matrix")
    integer(matrix["function"], 0, 65535, where + " GPIO matrix function")
    for key in ("input_only", "strapping"):
        _pins(matrix[key], die_pins, where + " " + key)
    if "usb_serial_jtag" in matrix:
        pair = _pins(matrix["usb_serial_jtag"], die_pins, where + " USB serial/JTAG")
        require(len(pair) == 2, f"{where}: expected USB DM and DP pins")
    port = matrix["io"]
    fields(port, ("provider", "contract", "clock"), (), where + " GPIO contract")
    name(port["provider"], where)
    require(isinstance(port["contract"], str) and re.fullmatch(r"[a-z][a-z0-9_.-]*@[1-9][0-9]*", port["contract"])
            and isinstance(port["clock"], str) and port["clock"] in soc["clocks"],
            f"{where}: invalid GPIO contract or clock")


def check_signals(soc, instance, spec, where):
    if "matrix" not in spec:
        return
    at = f"{where} {instance}"
    require("gpio_matrix" in soc, f"{at}: missing GPIO matrix")
    signals = obj(spec["matrix"], at + " matrix")
    require(signals, f"{at}: missing signal directions")
    for signal, direction in signals.items():
        name(signal, at)
        require(direction in ("in", "out", "inout"), f"{at}.{signal}: invalid signal direction")
    function = soc["gpio_matrix"]["function"]
    for options in spec["pinmux"].values():
        require(all(function not in values for values in options.values()),
                f"{at}: GPIO matrix function also declared as fixed IO MUX")


def peripheral(soc, instance, where):
    """A direct GPIO is the pad itself, without a separate virtual peripheral."""
    require(isinstance(instance, str), f"{where}: invalid peripheral")
    if instance in soc["pins"] and "gpio_matrix" in soc:
        return {**soc["gpio_matrix"]["io"], "selector": soc["pins"][instance],
                "parameters": {"output": {"values": [True, False]}}}
    require(instance in soc["peripherals"], f"{where}: unknown peripheral {instance}")
    return soc["peripherals"][instance]


def check_route(soc, key, route, where):
    at = where + " route " + key
    fields(route, ("instance", "pins", "function"), ("matrix_signals",), at)
    instance = route["instance"]
    spec = peripheral(soc, instance, at)
    pins = obj(route["pins"], at)
    require(pins and all(isinstance(p, str) and p in soc["pins"] for p in pins.values())
            and len(set(pins.values())) == len(pins), f"{where}: invalid or repeated pins in {key}: {pins}")
    function = integer(route["function"], 0, 65535, at)
    matrix = soc.get("gpio_matrix", {})
    via_matrix = function == matrix.get("function")
    mixed = set(tokens(route.get("matrix_signals", []), at))
    if mixed:
        require(not via_matrix and mixed < pins.keys(), f"{at}: expected a mix of fixed and matrix signals")
    if instance in soc["pins"]:
        require(via_matrix and pins == {"io": instance}, f"{at}: GPIO must name its own pad and matrix function")
        return
    signals = spec.get("matrix", {})
    if matrix:
        required = signals.keys() | spec["pinmux"].keys()
        require(pins.keys() == required, f"{at}: {instance} requires signals {sorted(required)}")
    for signal, pin in pins.items():
        if via_matrix or signal in mixed:
            require(signal in signals, f"{at}: {instance}.{signal} cannot use the GPIO matrix")
        else:
            require(function in spec["pinmux"].get(signal, {}).get(pin, []),
                    f"{at}: {instance}.{signal} cannot use {pin} AF{function}")
        if signals.get(signal, "in") != "in":
            require(pin not in matrix["input_only"], f"{at}: {instance}.{signal} cannot drive {pin}, input-only")


def _reserved_pins(layer, available, restrictions, where):
    for purpose, pins in obj(layer.get("reserved", {}), where + " reserved").items():
        name(purpose, where)
        owner = f"{layer['kind']}.{layer['id']}.{purpose}"
        for pin in _pins(pins, available, where + " " + owner):
            restrictions.setdefault(pin, set()).add(owner)


def package_constraints(model, where):
    """Intersect die, part, module and connector facts. Claims use this same intersection."""
    soc, board, module = model["soc"], model["board"], model.get("module")
    available = set(soc["pins"])
    restrictions = {}
    if module:
        require("storage" not in board, f"{where}: module already declares storage")
        require(isinstance(module["antenna"], str) and module["antenna"], f"{where}: invalid antenna")
        for clock, hz in obj(module.get("clocks", {}), where + " module clocks").items():
            integer(hz, 1, 2**32 - 1, f"{where} module clock {clock}")
            actual = board["clocks"].get(clock)
            require(actual == hz, f"{where}: {clock}={actual!r} differs from {module['id']} clock {hz} Hz")
        _reserved_pins(module, available, restrictions, where)
        visible = _pins(module["pins"], available, where + " " + module["id"])
        require(visible and "connectors" in board, f"{where}: missing module pins or board connectors")
        for pin in available - visible:
            restrictions.setdefault(pin, set()).add("module." + module["id"] + ".unavailable")
        available = visible
    if module or "storage" in board:
        storage = (module or board)["storage"]
        fields(storage, ("flash_bytes", "psram_bytes"), ("psram_mode",), where + " storage")
        integer(storage["flash_bytes"], 1, 2**63 - 1, where + " flash_bytes")
        integer(storage["psram_bytes"], 0, 2**63 - 1, where + " psram_bytes")
        if storage["psram_bytes"]:
            require(storage.get("psram_mode") in ("quad", "octal", "hex"),
                    f"{where}: installed PSRAM requires psram_mode (quad, octal, hex)")
        else:
            require("psram_mode" not in storage, f"{where}: psram_mode without PSRAM")
        model["storage"] = storage
    _reserved_pins(board, available, restrictions, where)
    onboard = set()
    for key in board.get("onboard", []):
        pads = set(board["routes"][key]["pins"].values())
        owner = f"board.{board['id']}.{key}"
        require(pads == set(board.get("reserved", {}).get(key, [])),
                f"{where}: onboard {key} must match its reserved pads")
        for pin in pads:
            require(restrictions[pin] == {owner}, f"{where}: onboard {key} overlaps {sorted(restrictions[pin])}")
        onboard.update(pads)
    if "connectors" in board:
        exposed = set()
        for connector, contacts in obj(board["connectors"], where + " connectors").items():
            name(connector, where)
            for contact, pin in obj(contacts, where + " " + connector).items():
                require(re.fullmatch(r"[1-9][0-9]*", contact) and isinstance(pin, str) and pin in available,
                        f"{where} {connector}.{contact}: {pin} unavailable on {(module or board)['id']}")
                exposed.add(pin)
        require(exposed, f"{where}: no GPIO on connectors")
        for pin in available - exposed - onboard:
            restrictions.setdefault(pin, set()).add("board." + board["id"] + ".no-connector")
    matrix = soc.get("gpio_matrix", {})
    console = board.get("console")
    internal = set()
    if console is not None:
        require(isinstance(console, str) and console in board["routes"], f"{where}: missing console route")
        link = board["routes"][console]
        require(link["instance"].startswith("uart.") and set(link["pins"]) == {"tx", "rx"},
                f"{where}: expected a UART console with TX and RX")
        internal.update(link["pins"].values())
    # Some boot straps are hard-wired to the console or a board peripheral.
    for pin in set(matrix.get("strapping", ())) - internal - onboard:
        restrictions.setdefault(pin, set()).add("soc." + soc["id"] + ".strapping")
    if restrictions:
        model["reserved"] = {pin: sorted(owners) for pin, owners in sorted(restrictions.items())}
