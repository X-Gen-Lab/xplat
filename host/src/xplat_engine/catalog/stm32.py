"""Cross-check reviewed package identities before the SDK selects startup and interrupt symbols."""
from xplat_engine.infrastructure.files import encoded, require, sha


PACKS = "platform/hardware/stm32-packs.json"
PROBES = "platform/hardware/stm32-probes.json"


def package_identity(hw):
    soc = hw["soc"]
    return sha(encoded({
        "part": hw["part"]["id"], "package": hw["part"]["package"],
        "soc": soc["id"], "device": soc["capabilities"]["cmsis_device"],
        "nvic": soc["capabilities"]["nvic_priority_bits"], "core": hw["core"],
        "architecture": hw["architecture"],
    }))


def check_package(hw, inputs):
    def document(path):
        key, member = inputs.locate("platform", inputs.roots["platform"], path, "STM32 hardware")
        data = inputs.document(key, member)
        require(isinstance(data, dict) and type(data.get("schema")) is int and data["schema"] == 1
                and isinstance(data.get("parts"), dict), f"{path}: invalid package review schema")
        return data

    part = hw["part"]["id"]
    pins, probes = document(PACKS), document(PROBES)
    require(pins["schema"] == probes["schema"] == 1 and part in pins["parts"] and part in probes["parts"],
            f"{part}: missing package or probe review")
    expected = pins["parts"][part]
    require(isinstance(expected, dict) and isinstance(probes["parts"][part], dict) and
            all(isinstance(expected.get(k), str) for k in ("abi_sha256", "probe_sha256")),
            f"{part}: missing ABI or probe review digest")
    require(expected["abi_sha256"] == package_identity(hw),
            f"{part}: CMSIS device, architecture or core differs from reviewed package")
    require(expected["probe_sha256"] == sha(encoded(probes["parts"][part])),
            f"{part}: probe profile differs from reviewed package")
    return probes["parts"][part]
