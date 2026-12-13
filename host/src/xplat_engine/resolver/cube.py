"""Bind native Cube files and reservations without claiming the project's startup or drivers."""
from pathlib import PurePosixPath
import re

from xplat_engine.infrastructure.files import require
from xplat_engine.model.manifest import fields, strings
from xplat_engine.model.native_sdk import source_sdk
from xplat_engine.model.sdk_manifest import CATALOG


def resolve_cube(plan, project, inputs):
    config = plan["build"]["config"]
    spec = project.data.get("cube")
    if config.get("framework") != "stm32cube":
        require("cube" not in project.data, "cube project requires a native STM32Cube target")
        return
    fields(config, {"framework", "sdk"}, "native STM32Cube")
    require(plan["build"]["backend"] == "native" and plan["domain"] == plan["owner"] == "native-owned"
            and "hardware" in plan, "native Cube project must own its hardware and runtime")
    require(not plan["build"]["files"] and not plan["generated"] and not plan["archives"]
            and plan["test"]["executor"] is None, "Cube project owns startup, runtime, configuration and linking")
    require(not plan["device_bindings"]["instances"] and not plan["providers"]
            and all(v["kind"] == "component" for v in plan["packages"].values())
            and all(v.get("policy") == "reserved" or v.get("owner") == "target." + plan["target"]
                    for v in plan["resource_assignments"].values()),
            "Cube owns initialization, interrupts and peripherals. Export portable components only")
    for role in ("sources", "headers"):
        selected = {key for package in plan["packages"].values() for key in package[role]}
        require(set(plan[role]) == selected and all(re.fullmatch(r"[a-zA-Z0-9_./+-]+", key) for key in selected),
                "Cube export accepts only portable module sources and headers")
    require(plan["sources"] and all(k.endswith(".c") for k in plan["sources"])
            and all(re.fullmatch(r"[a-zA-Z0-9_./+-]+", k) for k in plan["include_dirs"]),
            "Cube export needs C sources and portable include paths")
    fields(spec, {"files", "sdk_sources", "symbols", "memory_regions"}, "Cube project")
    fields(spec["memory_regions"], {"flash", "ram"}, "Cube memory regions", {"stack"})
    for names in spec["memory_regions"].values():
        require(strings(names, "Cube linker regions"), "declare at least one Cube linker region")
    files = strings(spec["files"], "Cube files")
    require("CMakeLists.txt" in files and any(f.endswith(".ld") for f in files),
            "Cube project must declare CMakeLists.txt and its linker script")
    sources = []
    for n, name in enumerate(sorted(files)):
        key, path = inputs.locate("project", project.path.parent, name, "Cube project")
        require(key == "project/" + name and key not in inputs.paths, f"shared or aliased Cube input: {name}")
        inputs.record(key, path)
        plan["build"]["files"][f"cube_{n}"] = key
        if path.suffix in (".c", ".s", ".S"):
            sources.append(key)
    require(sources, "missing native Cube application sources")
    require(isinstance(config["sdk"], str), "missing Cube source SDK identifier")
    sdk, identity = source_sdk(config["sdk"], inputs.roots["platform"])
    abi = plan["abi"]
    require(abi.get("part_id") in identity["release"]["targets"], "Cube SDK does not support this physical part")
    for key in ("cpu", "fpu_type") if abi.get("fpu") else ("cpu",):
        require(re.fullmatch(r"[a-z0-9.+-]+", abi.get(key, "")), f"invalid native Cube {key}")
    macro = abi.get("cmsis_device", "")
    require(re.fullmatch(r"STM32[A-Z]\d{3}x[A-Zx]", macro), "invalid Cube device macro")
    family = macro[:7].lower() + "xx"
    sdk_sources = strings(spec["sdk_sources"], "Cube SDK sources")
    required = {f"device/Source/Templates/gcc/startup_{macro.lower()}.s",
                f"device/Source/Templates/system_{family}.c"}
    require(required <= sdk_sources, "native Cube startup or SystemInit does not match the selected device")
    for key in sdk_sources:
        require(key in required or (PurePosixPath(key).parent == PurePosixPath("hal/Src")
                and re.fullmatch(f"{family}_(hal|ll)[_a-z0-9]*[.]c", PurePosixPath(key).name)),
                f"unexpected native Cube SDK source: {key}")
        require((sdk / key).is_file(), f"missing native Cube SDK source: {key}")
    symbols = strings(spec["symbols"], "Cube consumed component symbols")
    require(symbols and all(re.fullmatch(r"[a-zA-Z_]\w*", name) for name in symbols),
            "declare the consumed component symbols")
    key, path = inputs.locate("platform", inputs.roots["platform"], CATALOG, plan["target"])
    inputs.record(key, path)
    plan["cube"] = {"sdk": identity, "sources": sources, "sdk_sources": sorted(sdk_sources),
                    "symbols": sorted(symbols), "memory_regions": spec["memory_regions"]}
    plan["inputs"] = dict(sorted(inputs.digests.items()))
