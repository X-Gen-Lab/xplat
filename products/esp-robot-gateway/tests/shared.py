"""Verify common gateway source, compilation, linked symbols and model receipts."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess

from model_support import check, check_generation

SOURCE = "project/gateway/gateway.c"
MODELS = {"esp32-idf": "esp32", "esp32s3-idf55": "esp32s3", "esp32c3-idf": "esp32c3"}
TARGETS = {"host", *MODELS, "esp32s2-idf", "esp32c2-idf", "esp32c5-idf", "esp32c6-idf",
           "esp32h2-idf", "esp32p4-idf"}


def inspect(folder, shared):
    folder = folder.resolve(strict=True)
    elf = check_generation(folder, shared)
    manifest = json.loads((folder / "manifest.json").read_bytes())["files"]
    ir = json.loads((folder / "build-ir.json").read_bytes())
    lock = json.loads((folder / "platform.lock").read_bytes())
    target = ir["target"]
    app = "robot.linux" if target == "host" else "robot.esp"
    check(target in TARGETS and ir["application"] == app, "not a gateway image")
    check(lock["inputs"][SOURCE] == shared and ir["sources"].count(SOURCE) == 1, "wrong source in build")
    compiler = lock["compiler_headers"]
    if target == "host":
        command = compiler["translation/" + SOURCE]
        unit = rf"obj/{ir['sources'].index(SOURCE)}\.o"
    else:
        check(compiler["source_units"].count(SOURCE) == 1, "missing IDF translation unit")
        command = compiler["source_commands_sha256"]
        unit = r"esp-idf/xp_robot_gateway/libxp_robot_gateway\.a\(gateway\.c\.obj\)"
    symbols = subprocess.check_output(["nm", "--defined-only", folder / "app.elf"], text=True)
    addresses = dict((name, int(address, 16)) for address, name in
                     re.findall(r"^([0-9a-fA-F]+) T (robot_\w+)$", symbols, re.MULTILINE))
    link = (folder / "link.map").read_text()
    for symbol in ("robot_receive", "robot_expire", "robot_self_check"):
        match = re.search(r"\.text\." + symbol + r"\s+(0x[\da-fA-F]+)\s+0x[\da-fA-F]+\s+" + unit, link)
        check(match and int(match[1], 16) == addresses.get(symbol), f"{symbol} map and ELF disagree")
    result = {"app_elf": elf, "link_map": manifest["link.map"], "compilation": command,
              "addresses": addresses, "level": "build"}
    if target == "host" or target in MODELS:
        check("test-result.json" in manifest, "expected current execution receipt")
        receipt = json.loads((folder / "test-result.json").read_bytes())
        level = "host" if target == "host" else "model"
        check(receipt["exit_code"] == 0 and receipt["level"] == level, "failed execution")
        if level == "model":
            check(receipt["model"] == MODELS[target] and
                  any(event.get("console", "").startswith("Gateway ready") for event in receipt["observations"]) and
                  any(event.get("echo") for event in receipt["observations"]), "gateway startup or UART missing")
        result.update(level=level, receipt=manifest["test-result.json"])
    return target, result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--complete", action="store_true", help="require Linux and all nine IDF images")
    parser.add_argument("generations", nargs="+", type=Path, help="trusted build output current directories")
    args = parser.parse_args()
    shared = sha256((Path(__file__).resolve().parents[1] / "gateway/gateway.c").read_bytes()).hexdigest()
    images = {}
    for path in args.generations:
        target, result = inspect(path, shared)
        check(target not in images, f"duplicate target {target}")
        images[target] = result
    if args.complete:
        check(set(images) == TARGETS, f"missing targets {sorted(TARGETS - set(images))}")
    print(json.dumps({"source_sha256": shared, "images": images}, sort_keys=True))


if __name__ == "__main__":
    main()
