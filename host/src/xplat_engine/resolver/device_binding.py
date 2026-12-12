"""Generate static initialization data from resolved allocations."""
from xplat_engine.model.hardware import require


def static_initializer(module, device, spec, where):
    abi = module.get("device_bindings", {}).get(device["contract"])
    require(abi is not None, f"{where}: no static binding ABI for {device['contract']}")
    require(device["params"].keys() == spec["parameters"].keys(), f"{where}: incomplete device parameters")
    facts = {key: device[key] for key in ("selector", "function", "clock_hz")}
    routed = {"pin." + key: value for key, value in device["pins"].items()}
    configured = {"param." + key: value for key, value in device["params"].items()}
    facts.update(routed)
    facts.update(configured)
    members = set(abi["fields"])
    require((routed.keys() | configured.keys()) <= members <= facts.keys(),
            f"{where}: binding fields differ from routed pins or configured parameters")
    values = []
    for key in abi["fields"]:
        value = facts[key]
        require(type(value) in (int, bool) and 0 <= value <= 0xffffffff,
                f"{where}: {key} must fit an unsigned 32-bit static field")
        values.append(int(value))
    return {"header": abi["header"], "type": abi["type"], "init": abi["init"], "values": values}

def uart_initializer(device):
    return {"header": "xp_uart_binding.h", "type": "xp_uart_binding", "init": "xp_uart_configure",
            "values": [device["selector"], device["pins"]["tx"], device["pins"]["rx"], device["function"],
                       device["clock_hz"], device["params"]["baudrate"], device["divisor"]]}
