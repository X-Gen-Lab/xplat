#!/usr/bin/env python3
"""Compile independent catalog assertions against the pinned IDF's own SoC headers."""
import argparse
import ast
import json
import os
from pathlib import Path
import re
import subprocess

ROOT = Path(__file__).resolve().parents[2]
CATALOG = ROOT / "platform/hardware"
CHIPS = ("esp32", "esp32s3", "esp32c3", "esp32c6", "esp32s2", "esp32c2", "esp32h2", "esp32c5", "esp32p4")
CAPS = {"ble": "BT_SUPPORTED", "sdmmc": "SDMMC_HOST_SUPPORTED", "wifi_5ghz": "WIFI_SUPPORT_5G"}
POOLS = {"timer.GPTIMER": "SOC_TIMER_GROUP_TOTAL_TIMERS", "dma.SPI": "SOC_SPI_DMA_CHAN_NUM",
         "dma.AHB_GDMA": "SOC_GDMA_PAIRS_PER_GROUP_MAX", "dma.AXI_GDMA": "SOC_GDMA_PAIRS_PER_GROUP_MAX",
         "rmt.TX": "SOC_RMT_TX_CANDIDATES_PER_GROUP", "rmt.RX": "SOC_RMT_RX_CANDIDATES_PER_GROUP",
         "pcnt.UNIT": "SOC_PCNT_UNITS_PER_GROUP"}
IRQ = {"TWAI0": "TWAI", "ADC": "APB_ADC", "EMAC0": "ETH_MAC", "SDMMC0": "SDIO_HOST"}


def read(path):
    return json.loads(path.read_bytes())


def require(ok, message):
    if not ok:
        raise ValueError(message)


def supported_targets(path):
    for item in ast.parse(path.read_text(encoding="utf-8")).body:
        if isinstance(item, ast.Assign) and getattr(item.targets[0], "id", None) == "SUPPORTED_TARGETS":
            return set(ast.literal_eval(item.value))
    raise ValueError("IDF official supported target list missing")


def check_chip(chip, sdk, compiler):
    soc = read(CATALOG / "socs" / (chip + ".json"))
    core = read(CATALOG / "socs" / soc["core"])["capabilities"]
    root = sdk / "components/soc" / chip
    headers = ["esp_bit_defs.h", "soc/soc_caps.h", "soc/interrupts.h", "soc/uart_pins.h", "soc/spi_pins.h"]
    if chip == "esp32p4":
        headers.append("soc/sdmmc_pins.h")
    lines = [f'#include "{header}"' for header in headers]
    if chip == "esp32":
        lines.insert(0, "#define SOC_CAPS_ECO_VER 300")  # ESP32-D0WD-V3

    def equal(symbol, value):
        require(type(value) is int and re.fullmatch(r"[A-Za-z0-9_]+", symbol), f"bad assertion {symbol}")
        lines.append(f'_Static_assert(({symbol}) == ({value}), "{chip} {symbol} expected {value}");')

    def flag(symbol, enabled):
        lines.extend([f"#if ({symbol}) != {int(enabled)}", f"#error {chip} {symbol} expected {enabled}", "#endif"])

    pads, matrix, peripherals = soc["pins"], soc["gpio_matrix"], soc["peripherals"]
    equal("SOC_CPU_CORES_NUM", core["cores"])
    flag("SOC_CPU_HAS_FPU", core["fpu"])
    for fact, enabled in soc["capabilities"].items():
        require(re.fullmatch(r"[a-z0-9_]+", fact), f"invalid capability {fact}")
        flag("SOC_" + CAPS.get(fact, fact.upper() + "_SUPPORTED"), enabled)
    equal("SOC_GPIO_VALID_GPIO_MASK", sum(1 << n for n in pads.values()))
    equal("SOC_GPIO_VALID_OUTPUT_GPIO_MASK", sum(1 << n for key, n in pads.items() if key not in matrix["input_only"]))
    equal("PIN_FUNC_GPIO", matrix["function"])
    flag("SOC_USB_SERIAL_JTAG_SUPPORTED", "usb_serial_jtag" in matrix)
    for pair, pin in zip(("DM", "DP"), matrix.get("usb_serial_jtag", [])):
        equal("USB_INT_PHY0_" + pair + "_GPIO_NUM", pads[pin])
    for category, symbol, offset in [("uart", "SOC_UART_HP_NUM", 0), ("i2c", "SOC_HP_I2C_NUM", 0),
                                     ("spi", "SOC_SPI_PERIPH_NUM", 1), ("pwm", "SOC_LEDC_TIMER_NUM", 0)]:
        equal(symbol, sum(key.startswith(category + ".") for key in peripherals) + offset)
    for timer in soc["timers"].values():
        equal("SOC_LEDC_TIMER_BIT_WIDTH", timer["parameters"]["width_bits"])
    for name, capacity in soc["sdk_pools"].items():
        if name == "dma.DW_GDMA":
            header = (sdk / "components/hal/esp32p4/include/hal/dw_gdma_ll.h").read_text(encoding="utf-8")
            match = re.search(r"^#define\s+DW_GDMA_LL_CHANNELS_PER_GROUP\s+(\d+)", header, re.MULTILINE)
            require(match and int(match[1]) == capacity, "P4 DW_GDMA pool differs from HAL")
        else:
            equal("SOC_CPU_INTR_NUM" if name.startswith("irq.CPU") else POOLS[name], capacity)
    for name, number in soc["interrupts"].items():
        source = name.split(".")[1]
        if source.startswith("I2C") and chip != "esp32p4":
            source = source.replace("I2C", "I2C_EXT")
        if source == "SPI2":
            source = {"esp32c5": "GPSPI2", "esp32h2": "GSPI2", "esp32c6": "GSPI2"}.get(chip, source)
        equal("ETS_" + IRQ.get(source, source) + "_INTR_SOURCE", number)

    for name, spec in peripherals.items():
        mux = spec["pinmux"]
        prefix = name.split(".")[1]
        if name.startswith("uart."):
            for signal in ("tx", "rx"):
                port = f"U{spec['selector']}{signal.upper()}D"
                pin, funcs = next(iter(mux.get(signal, {}).items()), (None, [-1]))
                equal(port + "_GPIO_NUM", pads.get(pin, -1))
                if pin:
                    equal(port + "_MUX_FUNC", funcs[0])
        elif name.startswith("spi.") and mux:
            for signal, candidates in mux.items():
                pin, funcs = next(iter(candidates.items()))
                equal(prefix + "_FUNC_NUM", funcs[0])
                equal(prefix + "_IOMUX_PIN_NUM_" + ("CLK" if signal == "sclk" else signal.upper()), pads[pin])
        elif name.startswith("sdmmc."):
            for signal, candidates in mux.items():
                pin, funcs = next(iter(candidates.items()))
                equal("SDMMC_SLOT0_FUNC", funcs[0])
                equal("SDMMC_SLOT0_IOMUX_PIN_NUM_" + signal.upper(), pads[pin])
        elif name.startswith("emac."):
            for signal, candidates in mux.items():
                role = "RMII_CLK" if signal == "clk" else "PHY_" + signal.upper()
                for pin, funcs in candidates.items():
                    equal(f"FUNC_GPIO{pads[pin]}_EMAC_{role}_PAD", funcs[0])
    includes = [sdk / "components/esp_common/include", root / "include", root / "register"]
    if chip == "esp32p4":
        includes.append(root / "register/hw_ver1")
    subprocess.run([compiler, "-std=c17", "-Werror", "-fsyntax-only", "-x", "c",
                    *("-I" + str(folder) for folder in includes), "-"],
                   check=True, input="\n".join(lines) + "\n", text=True)
    print(f"{chip} OK ({len(pads)} pads, {len(peripherals)} route declarations, {len(soc['interrupts'])} IRQs)")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--idf", type=Path, default=os.getenv("IDF_PATH"), required="IDF_PATH" not in os.environ)
    parser.add_argument("--cc", default="cc")
    args = parser.parse_args()
    sdk = args.idf.resolve()
    commit = subprocess.check_output(["git", "-C", str(sdk), "rev-parse", "HEAD"], text=True).strip()
    constants = "tools/idf_py_actions/constants.py"
    subprocess.run(["git", "-C", str(sdk), "diff", "--quiet", "HEAD", "--", constants, "components/soc",
                    "components/hal/esp32p4/include/hal/dw_gdma_ll.h", "components/esp_common/include"], check=True)
    supported = supported_targets(sdk / constants)
    for chip in CHIPS:
        target = chip + ("-idf55" if chip == "esp32s3" else "-idf")
        config = read(ROOT / "platform/targets" / (target + ".json"))["config"]
        require(config["board"] == chip and chip in supported, f"{target} is not a supported IDF target")
        require(config["sdk_commit"] == commit, f"wrong SDK commit {commit} for {target}")
        check_chip(chip, sdk, args.cc)
    print(f"Validated {len(CHIPS)} catalogs against ESP-IDF {commit}")


if __name__ == "__main__":
    main()
