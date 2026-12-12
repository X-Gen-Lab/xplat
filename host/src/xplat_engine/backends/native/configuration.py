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
    require(set(plan["build"]["files"]) <= {"kconfig"}, "unsupported native file role")
    return config


def kconfig_values(fragment):
    values = {}
    for raw in fragment.read_text(encoding="utf-8-sig").splitlines():
        line = raw.strip()
        disabled = re.fullmatch(r"# (CONFIG_\w+) is not set", line)
        if disabled:
            values[disabled[1]] = "n"
        elif line and not line.startswith("#"):
            match = re.fullmatch(r"(CONFIG_\w+)=(.*)", line)
            require(match, f"invalid native Kconfig assignment in {fragment.name}: {line}")
            value = match[2].strip()
            if re.fullmatch(r"[+-]?[0-9]+", value):
                value = int(value, 10)
            elif re.fullmatch(r"0[xX][0-9a-fA-F]+", value):
                value = int(value, 16)
            values[match[1]] = value
    return values


def check_kconfig(fragment, effective):
    selected = kconfig_values(effective)
    for name, value in kconfig_values(fragment).items():
        actual = selected.get(name, "n")  # Kconfig omits symbols with disabled dependencies.
        require(value == actual, f"native Kconfig {name}: requested {value!r}, effective {actual!r}")
