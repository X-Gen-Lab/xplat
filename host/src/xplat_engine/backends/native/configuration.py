"""Validate native declarations and compare the effective Kconfig values."""
import re

from xplat_engine.infrastructure.files import require
from xplat_engine.model.manifest import fields


def native_config(plan):
    config = plan["build"]["config"]
    fields(config, {"framework", "sdk_commit", "board", "requires"}, "native backend config")
    require(config["framework"] in ("esp-idf", "zephyr"), "native framework must be esp-idf or zephyr")
    require(isinstance(config["sdk_commit"], str) and re.fullmatch(r"[a-f0-9]{40}", config["sdk_commit"]),
            "native SDK needs a full Git commit")
    board = config["board"]
    require(isinstance(board, str) and re.fullmatch(r"[a-z][a-z0-9_]*(?:/[a-z0-9_]+)*", board), "invalid native board")
    requires = config["requires"]
    require(isinstance(requires, list) and all(isinstance(s, str) and re.fullmatch(r"[A-Za-z][A-Za-z0-9_]+", s)
            for s in requires) and len(set(requires)) == len(requires), "invalid native component requirements")
    require(config["framework"] == "esp-idf" or not requires, "declare Zephyr features in the Kconfig input")
    roles = {"kconfig", "soc_defaults", "board_defaults"} if config["framework"] == "esp-idf" else {"kconfig"}
    require(set(plan["build"]["files"]) <= roles, "unsupported native file role")
    return config


def kconfig_values(fragment, *, literals=False):
    values = {}
    for raw in fragment.read_text(encoding="utf-8-sig").splitlines():
        line = raw.strip()
        disabled = re.fullmatch(r"# (CONFIG_\w+) is not set", line)
        if disabled:
            name, value = disabled[1], "n"
        elif line and not line.startswith("#"):
            match = re.fullmatch(r"(CONFIG_\w+)=(.*)", line)
            require(match, f"invalid native Kconfig assignment in {fragment.name}: {line}")
            value = match[2].strip()
            if not literals and re.fullmatch(r"[+-]?[0-9]+", value):
                value = int(value, 10)
            elif not literals and re.fullmatch(r"0[xX][0-9a-fA-F]+", value):
                value = int(value, 16)
            name = match[1]
        else:
            continue
        require(name not in values, f"duplicate Kconfig assignment {name} in {fragment.name}")
        values[name] = value
    return values


def check_kconfig(fragment, effective):
    selected = kconfig_values(effective)
    for name, value in kconfig_values(fragment).items():
        actual = selected.get(name, "n")  # Kconfig omits symbols with disabled dependencies.
        require(value == actual, f"native Kconfig {name}: requested {value!r}, effective {actual!r}")


def merged_defaults(plan, stage, *, literals=False):
    """An explicit product override may replace a feature default, never a physical constraint."""
    options = plan["esp_idf"]
    overrides = set(options["overrides"])
    result, owners, raw = {}, {}, {}
    for layer in options["layers"]:
        owner = layer["owner"]
        path = stage / layer["file"]
        if literals:
            raw.update(kconfig_values(path, literals=True))
        for symbol, value in kconfig_values(path).items():
            if symbol in owners and result[symbol] != value:
                old = owners[symbol]
                require(owner == "product" and symbol in overrides and old not in ("board_defaults", "soc_defaults"),
                        f"Kconfig conflict {symbol}: {old} and {owner} ({layer['file']})")
                overrides.remove(symbol)
            if owner in ("soc_defaults", "board_defaults"):
                owners[symbol] = owner
            else:
                owners.setdefault(symbol, owner)
            result[symbol] = value
    require(not overrides, f"unused Kconfig overrides: {sorted(overrides)}")
    if options["partitions"]:
        for symbol, value in {"CONFIG_PARTITION_TABLE_CUSTOM": "y",
                              "CONFIG_PARTITION_TABLE_CUSTOM_FILENAME": '"partitions.csv"'}.items():
            require(result.setdefault(symbol, value) == value, f"partition input conflicts with {symbol}")
    else:
        require(result.get("CONFIG_PARTITION_TABLE_CUSTOM") != "y", "missing frozen partition table")
    return {**result, **raw} if literals else result


def check_idf_console(hardware, selected):
    board = hardware.get("board", {})
    if "console" not in board:
        return
    soc = hardware["soc"]
    route = board["routes"][board["console"]]
    instance = route["instance"]
    where = f"{board['id']}@{board['revision']} console {instance}"
    custom = selected.get("CONFIG_ESP_CONSOLE_UART_CUSTOM") == "y"
    number = selected.get("CONFIG_ESP_CONSOLE_UART_NUM")
    require(selected.get("CONFIG_ESP_CONSOLE_UART") == "y"
            and (custom or selected.get("CONFIG_ESP_CONSOLE_UART_DEFAULT") == "y")
            and number == soc["peripherals"][instance]["selector"],
            f"{where} conflicts with CONFIG_ESP_CONSOLE_UART_NUM={number!r}")
    # Both the bootloader and app resolve -1 to UART0's direct IO MUX pad.
    default = soc["peripherals"].get("uart.UART0", {}).get("pinmux", {})
    for signal, pin in route["pins"].items():
        symbol = f"CONFIG_ESP_CONSOLE_UART_{signal.upper()}_GPIO"
        actual = selected.get(symbol) if custom else -1
        matches = pin in default.get(signal, {}) if actual == -1 else actual == soc["pins"][pin]
        require(matches, f"{where} needs {pin}, effective {symbol}={actual!r}")
    if selected.get("CONFIG_ESP_CONSOLE_SECONDARY_USB_SERIAL_JTAG") == "y":
        pads = soc["gpio_matrix"].get("usb_serial_jtag")
        require(pads, f"{where}: secondary USB console has no declared pins")
        # A hidden connector can reserve a USB pad on a legacy board. An
        # unrelated peripheral or a module's unavailable pad cannot supply it.
        allowed = {f"board.{board['id']}.{role}" for role in ("usb", "no-connector")}
        wired = {pin for key in board.get("onboard", []) for pin in board["routes"][key]["pins"].values()}
        for pin in pads:
            owners = hardware.get("reserved", {}).get(pin, [])
            require(owners and set(owners) <= allowed and pin not in wired,
                    f"{where}: secondary USB console needs reserved {pin}, owners {owners}")


def check_idf_config(plan, stage, menu):
    """Use the SDK's actual symbol tree, including disabled dependencies."""
    known = set()
    pending = list(menu)
    while pending:
        entry = pending.pop()
        if entry.get("name"):
            known.add("CONFIG_" + entry["name"])
        pending.extend(entry.get("children", []))
    selected = kconfig_values(stage / "native-project/sdkconfig")
    for key, value in merged_defaults(plan, stage).items():
        require(key in known, f"unknown Kconfig symbol for selected SDK and components: {key}")
        actual = selected.get(key, "n")
        require(actual == value, f"native Kconfig {key}: requested {value!r}, effective {actual!r}")
    check_idf_console(plan.get("hardware", {}), selected)
    hardware = plan.get("hardware", {})
    xtal = hardware.get("clocks", {}).get("xtal")
    if xtal is not None and "CONFIG_XTAL_FREQ" in selected:
        mhz = selected["CONFIG_XTAL_FREQ"]
        auto = mhz == 0 and selected.get("CONFIG_XTAL_FREQ_AUTO") == "y"
        require(auto or type(mhz) is int and mhz * 1000000 == xtal,
                f"CONFIG_XTAL_FREQ={mhz!r} differs from board crystal {xtal} Hz")
    storage = hardware.get("storage", {})
    if "flash_bytes" in storage:
        mib, remainder = divmod(storage["flash_bytes"], 1048576)
        require(not remainder and selected.get("CONFIG_ESPTOOLPY_FLASHSIZE") == f'"{mib}MB"',
                "Kconfig flash size differs from board storage")
        if selected.get("CONFIG_SPIRAM") == "y":
            require(storage.get("psram_bytes", 0) > 0, "Kconfig requests PSRAM on a board without PSRAM")
            modes = {"quad": "QUAD", "octal": "OCT", "hex": "HEX"}
            mode = modes.get(storage.get("psram_mode"))
            active = [bus for bus in modes.values() if selected.get("CONFIG_SPIRAM_MODE_" + bus) == "y"]
            require(mode and active == [mode],
                    f"PSRAM bus differs from board storage, expected CONFIG_SPIRAM_MODE_{mode}=y, got {active}")
            for size in (2, 4, 8, 16, 32, 64):
                if selected.get(f"CONFIG_SPIRAM_TYPE_ESPPSRAM{size * 8}") == "y":
                    require(size * 1048576 == storage["psram_bytes"], "configured PSRAM density differs from module")
    return selected
