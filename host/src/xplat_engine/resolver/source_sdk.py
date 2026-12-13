"""Bind verified source releases to the same files, generated inputs and GNU IR as board code."""
from pathlib import Path
import re

from xplat_engine.model.hardware import require
from xplat_engine.model.manifest import fields, strings
from xplat_engine.model.native_sdk import source_sdk
from xplat_engine.resolver.cortex_layout import partition_layout, linker_script, staging_header


def _cube_selection(spec, requests):
    groups = {key: strings(spec[key], "Cube " + key) for key in ("hal", "ll")}
    for owner, request in sorted(requests.items()):
        for group, modules in request.items():
            require(group in groups, f"{owner}: unsupported Cube SDK group {group}")
            groups[group].update(modules)
    return {key: sorted(value) for key, value in groups.items()}


def _cube_modules(spec, root, family, generated):
    # Match the selected upstream template, including its clock and callback defaults.
    required = {"gpio", "rcc", "cortex", "pwr", "flash"}
    dependencies = {"uart": {"dma"}, "spi": {"dma"}, "i2c": {"dma"}, "tim": {"dma"},
                    "adc": {"dma"}, "rtc": {"pwr"}, "fdcan": {"dma"}}
    hal = strings(spec["hal"], "HAL modules") | required
    ll = strings(spec["ll"], "LL modules")
    for module in list(hal):
        hal.update(dependencies.get(module, ()))
    template = (root / "hal/Inc" / f"{family}_hal_conf_template.h").read_text(encoding="utf-8-sig")
    available = set()

    def select(match):
        name = match[1].lower()
        available.add(name)
        return match[0] if name in hal else ""

    config = re.sub(r"^[ \t]*#define[ \t]+HAL_([A-Z0-9_]+)_MODULE_ENABLED\b[^\n]*", select, template, flags=re.M)
    require(hal <= available, f"unsupported HAL modules: {sorted(hal - available)}")
    generated[f"generated/{family}_hal_conf.h"] = config
    generated["generated/xplat_cube.h"] = f'#pragma once\n#include "{family}_hal.h"\n' + "".join(
        f'#include "{family}_ll_{module}.h"\n' for module in sorted(ll))
    generated["generated/xplat_cube.h"] += "int xp_cube_poll_ready(void);\n"
    sources = [f"hal/Src/{family}_hal.c"]
    for kind, modules in (("hal", hal), ("ll", ll)):
        for module in sorted(modules):
            require(re.fullmatch(r"[a-z][a-z0-9_]*", module), f"invalid {kind} module: {module}")
            base = f"hal/Src/{family}_{kind}_{module}"
            sources.append(base + ".c")
            if (root / (base + "_ex.c")).is_file():
                sources.append(base + "_ex.c")
    return sources


def _cube(target, project, hw, inputs, files, search, support, packages, root, identity, requests):
    data = target.data
    spec = data["source_sdk"]
    fields(spec, {"adapter", "id", "hal", "ll", "ram"}, "Cube SDK", {"revision"})
    require(data["domain"] in {"bare", "freertos"} and data["image"] in {"boot", "app", "staging", "a", "b"},
            "unsupported Cube runtime or image role")
    require(data.get("abi", {}).get("security_domain", "nonsecure") == "nonsecure",
            "source SDK only supports nonsecure application images")
    hardware = hw["hardware"]
    require(hardware["part"]["id"] in identity["release"]["targets"], "SDK incompatible with physical part")
    device = hardware["soc"]["capabilities"].get("cmsis_device")
    require(isinstance(device, str) and re.fullmatch(r"STM32[A-Z]\d{3}x[A-Zx]", device), "invalid CMSIS device macro")
    family = device[:7].lower() + "xx"
    core = hardware["core"]["capabilities"]
    cpu = core["cpu"]
    abi = ["-mcpu=" + cpu, "-mthumb"]
    if core.get("fpu"):
        abi.extend(["-mfpu=" + core["fpu_type"], "-mfloat-abi=hard"])
    layout = partition_layout(project.get("layout", {}), data["image"], hardware, spec["ram"])
    dma_bank = hardware["memory"][layout["dma_bank"]]
    for name, route in hardware["soc"]["dma"].items():
        if name in hw["resource_assignments"]:
            require(route.get("controller") in dma_bank.get("dma", ()),
                    f"{name}: {route.get('controller')} cannot access the linked DMA bank {layout['dma_bank']}")
    generated = hw["generated"]
    layout_key = "generated/linker.ld"
    if "linker" not in support:
        generated[layout_key] = linker_script(layout, hardware["memory"])
        support["linker"] = layout_key
        staging = staging_header(layout, hardware["memory"]["flash"]["origin"])
        if staging:
            generated["generated/xplat_staging.h"] = staging
    sources = [f"device/Source/Templates/gcc/startup_{device.lower()}.s",
               f"device/Source/Templates/system_{family}.c"]
    selected = _cube_selection(spec, requests)
    sources += _cube_modules(selected, root, family, generated)
    generated["generated/xplat_cube.h"] += "".join(
        f"#define XPLAT_{clock.upper()}_HZ {hz}U\n" for clock, hz in sorted(hardware["clocks"].items()))
    require(len(set(sources)) == len(sources), "duplicate SDK translation unit")
    for folder in ("core/CMSIS/Core/Include", "device/Include", "hal/Inc"):
        search.add("sdk/" + folder)
        for header in sorted((root / folder).rglob("*.h")):
            if folder == "device/Include" and header.name not in {
                    f"{family}.h", f"{device.lower()}.h", f"system_{family}.h"}:
                continue
            key = "sdk/" + header.relative_to(root).as_posix()
            inputs.record(key, header)
            files["headers"].append(key)
    for source in sources:
        key = "sdk/" + source
        require((root / source).is_file(), f"missing SDK translation unit: {source}")
        inputs.record(key, root / source)
        files["sources"].append(key)
    for key in generated.keys() - set(files["headers"]) - set(files["sources"]):
        if key.endswith(".h"):
            files["headers"].append(key)
    files["headers"].sort()
    search.add("generated")
    flags = ["-ffreestanding", "-DXPLAT_CUBE", "-D" + device, "-DUSE_HAL_DRIVER"]
    if any(hardware["memory"][layout[key]].get("power_domain") == "d2" for key in ("ram", "dma_bank")):
        flags.append("-DDATA_IN_D2_SRAM")
    if selected["ll"]:
        flags.append("-DUSE_FULL_LL_DRIVER")
    if data["domain"] == "freertos":
        from xplat_engine.model.freertos import cortex_kernel, kernel_config
        require("runtime.cortex-rtos" in packages, "FreeRTOS target requires an execution.periodic consumer")
        data["archives"] = [*data.get("archives", []), cortex_kernel(cpu, abi, revision=spec.get("revision"))]
        generated["generated/FreeRTOSConfig.h"] = kernel_config(cpu, hardware["soc"]["capabilities"]["nvic_priority_bits"])
        files["headers"].append("generated/FreeRTOSConfig.h")
        flags.append("-DUSE_FREERTOS")
    else:
        require("runtime.cortex-rtos" not in packages, "FreeRTOS provider selected on bare-metal")
    require(not data["config"], "source SDK target derives its GNU configuration from hardware")
    data["config"] = dict(tools={key: "arm-none-eabi-" + key for key in ("gcc", "objdump", "objcopy")},
                          tool_prefix_env="CROSS", triple="arm-none-eabi", abi=abi, cflags=flags,
                          ldflags=["-nostdlib"], libs=["gcc"], newlib_headers=True,
                          runtime_files=["libgcc.a"],
                          outputs={"app.bin": ["-O", "binary"], "app.hex": ["-O", "ihex"]},
                          memory_regions={"flash": ["FLASH"], "stack": ["STACK"],
                                          "ram": ["RAM"] + (["DMA"] if layout["ram"] != layout["dma_bank"] else [])})
    return {"layout": layout}


ADAPTERS = {"stm32cube": _cube}


def bind_sdk(target, project, hw, inputs, files, search, support, packages, requests):
    spec = target.data["source_sdk"]
    require(target.data["backend"] == "gnu" and target.data.get("owner", "platform-owned") == "platform-owned"
            and "hardware" in hw, "source SDK requires platform-owned GNU hardware")
    require(isinstance(spec, dict) and isinstance(spec.get("id"), str)
            and isinstance(spec.get("adapter"), str) and spec["adapter"] in ADAPTERS, "invalid source SDK adapter")
    for owner, request in requests.items():
        require(request["adapter"] == spec["adapter"], f"{owner}: incompatible source SDK adapter")
    requested = {owner: request["modules"] for owner, request in requests.items()}
    root, identity = source_sdk(spec["id"], inputs.roots["platform"])
    result = ADAPTERS[spec["adapter"]](target, project, hw, inputs, files, search, support, packages, root, identity,
                                       requested)
    result["source_sdk"] = {"schema": 1, "id": spec["id"], "identity": identity, "adapter": spec["adapter"]}
    return result
