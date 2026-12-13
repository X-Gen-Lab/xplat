"""Cross-check reviewed package identities before the SDK selects startup and interrupt symbols."""
from xplat_engine.infrastructure.files import encoded, require, sha


PACKS = "platform/hardware/stm32-packs.json"
PROBES = "platform/hardware/stm32-probes.json"


def package_identity(hw):
    """Bind effective silicon facts, independent of the path used to import each layer."""
    silicon = {"architecture": hw["architecture"]}
    for layer, parent in (("part", "soc"), ("soc", "core"), ("core", "architecture")):
        silicon[layer] = {k: v for k, v in hw[layer].items() if k != parent}
    for selection in ("pins", "peripherals"):
        if selection in silicon["part"]:
            silicon["part"][selection] = sorted(silicon["part"][selection])
    return sha(encoded(silicon))


def check_package(hw, inputs):
    def document(path):
        key, member = inputs.locate("platform", inputs.roots["platform"], path, "STM32 hardware")
        data = inputs.document(key, member)
        require(isinstance(data, dict) and type(data.get("schema")) is int and data["schema"] == 1
                and isinstance(data.get("parts"), dict), f"{path}: invalid package review schema")
        return data

    require("part" in hw, "STM32 hardware needs a reviewed package")
    part = hw["part"]["id"]
    pins, probes = document(PACKS), document(PROBES)
    require(pins["schema"] == probes["schema"] == 1 and part in pins["parts"] and part in probes["parts"],
            f"{part}: missing package or probe review")
    expected = pins["parts"][part]
    require(isinstance(expected, dict) and isinstance(probes["parts"][part], dict) and
            all(isinstance(expected.get(k), str) for k in ("abi_sha256", "probe_sha256")),
            f"{part}: missing ABI or probe review digest")
    require(expected["abi_sha256"] == package_identity(hw),
            f"{part}: part, memory, SoC resources, core or architecture differs from reviewed package")
    silicon = hw["soc"]["memory"] | hw["part"]["memory"]
    assembly = hw["board"].get("memory", {})
    for bank, region in assembly.items():
        require(bank not in silicon and region.get("usage") == "other" and
                region.get("alias_of") not in silicon,
                f"{part}: board memory {bank} cannot define an on-chip bank or alias")
    require(hw["memory"] == silicon | assembly, f"{part}: memory differs from reviewed package and board")
    for clock, spec in hw["soc"]["clocks"].items():
        expected_hz = spec.get("reset_hz")
        actual = hw["clocks"].get(clock)
        require(expected_hz and actual == expected_hz,
                f"{part}: clock.{clock} needs {expected_hz} Hz at reset, board offers {actual!r}")
    require(hw["clocks"] == hw["board"]["clocks"] and hw["clocks"].keys() == hw["soc"]["clocks"].keys(),
            f"{part}: board clock plan differs")
    require(expected["probe_sha256"] == sha(encoded(probes["parts"][part])),
            f"{part}: probe profile differs from reviewed package")
    return probes["parts"][part]
