"""Bind a Zephyr board to physical hardware without admitting a second driver owner."""
from xplat_engine.infrastructure.files import require
from xplat_engine.model.sdk_manifest import CATALOG, read_catalog


def resolve_zephyr(plan, inputs):
    config = plan["build"]["config"]
    if config.get("framework") != "zephyr" or plan["build"]["backend"] != "native":
        return
    require(plan["domain"] == plan["owner"] == "native-owned", "Zephyr must own the native runtime")
    platform = inputs.roots["platform"]
    matches = [value for value in read_catalog(platform).values()
               if value["adapter"] == "zephyr" and value["commit"] == config.get("sdk_commit")
               and config.get("board") in value["targets"]]
    require(len(matches) == 1, "Zephyr board or SDK revision is missing or ambiguous")
    release = matches[0]
    if "boards" not in release:
        require("hardware" not in plan, "Zephyr simulator cannot own a physical target")
        return
    board = release["boards"][config["board"]]
    abi = plan["abi"]
    require("hardware" in plan and plan["board"] == board["board"] and abi.get("part_id") == board["part"]
            and abi.get("architecture_id") == board["architecture"],
            f"{config['board']}: Zephyr board and physical target disagree")
    require(not plan["device_bindings"]["instances"] and not plan["providers"]
            and all(entry["kind"] == "component" for entry in plan["packages"].values()),
            "Zephyr owns the drivers and runtime. Select portable components only")
    require(all(v.get("policy") == "reserved" or v.get("owner") == "target." + plan["target"]
                for v in plan["resource_assignments"].values()),
            "Zephyr owns peripheral assignments through Devicetree")
    require(plan["test"]["executor"] != "zephyr-native", "Zephyr native_sim cannot execute a board image")
    # The lock also binds the resolved package trees and observed native tools.
    key, path = inputs.locate("platform", platform, CATALOG, plan["target"])
    inputs.record(key, path)
    plan["inputs"][key] = inputs.digests[key]
