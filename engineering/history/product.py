#!/usr/bin/env python3
"""Validate and package the multi-board engineering reference product."""
import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import sys
import tempfile
import zipfile

if __package__:
    from . import resources
else:
    import resources

ROOT = Path(__file__).resolve().parents[2]
# Entries describe the registered engineering builds, including their actual link origins.
ESP_TARGET = ("esp32-s3-devkitc-1", "contract-v1")
ESP_ROOT = "engineering/records/esp32s3/"
# Each role maps to its registered build output, address and file encoding.
BOARDS = {
    ("atmega328p-16mhz-ref", "contract-v1"): (
        0, 32768, {"app": ("engineering/records/avr/link-echo.hex", 0, "ihex16")}
    ),
    ("nucleo-g474re", "contract-v1"): (
        0x08000000, 512 * 1024, {
            "app": ("engineering/records/g474/g474-freertos/app.bin", 0x08000000, "binary")
        }
    ),
    ESP_TARGET: (
        0, 2 * 1024 * 1024, {
            "app": (ESP_ROOT + "xplat_s3_gateway.bin", 0x10000, "binary"),
            "bootloader": (ESP_ROOT + "bootloader/bootloader.bin", 0, "binary"),
            "partition-table": (ESP_ROOT + "partition_table/partition-table.bin", 0x8000, "binary")
        }
    ),
}

PRODUCTS = {
    "robot-two-node": set(BOARDS) - {ESP_TARGET},
    "robot-three-node": set(BOARDS),
}


def keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate key: {key}")
        result[key] = value
    return result


def require(condition, message):
    if not condition:
        raise ValueError(message)


def fields(obj, names):
    require(isinstance(obj, dict) and set(obj) == set(names.split()), f"expected fields: {names}")


def identifier(value):
    require(isinstance(value, str) and re.fullmatch(r"[a-z][a-z0-9-]{0,47}", value),
            f"invalid identifier: {value}")
    return value


def hex_span(data):
    addresses = set()
    done = False
    for line in data.decode("ascii").splitlines():
        require(not done and re.fullmatch(r":[0-9a-fA-F]+", line), "unexpected Intel HEX line")
        record = bytes.fromhex(line[1:])
        require(len(record) >= 5 and len(record) == record[0] + 5 and sum(record) % 256 == 0,
                "invalid Intel HEX length or checksum")
        address = int.from_bytes(record[1:3], "big")
        if record[3] == 1:
            require(address == 0 and record[0] == 0, "malformed Intel HEX EOF")
            done = True
            continue
        require(record[3] == 0 and record[0] > 0, "unsupported Intel HEX record")
        interval = range(address, address + record[0])
        require(address + record[0] <= 65536 and addresses.isdisjoint(interval),
                "overlapping or out-of-range Intel HEX record")
        addresses.update(interval)
    require(done and addresses, "missing Intel HEX data or EOF")
    return min(addresses), max(addresses) + 1, len(addresses)


def input_path(root, relative):
    require(isinstance(relative, str), "expected relative image path")
    path = PurePosixPath(relative)
    require(not path.is_absolute() and ".." not in path.parts and "\\" not in relative
            and str(path) == relative, "expected normalized relative image path")
    actual = (root / path).resolve(strict=True)
    require(actual.is_relative_to(root) and actual.is_file(), "image escapes the input root")
    return actual


def slots_for(target, base, capacity):
    slots = {}
    require(isinstance(target["slots"], list) and target["slots"], "missing slot table")
    for slot in target["slots"]:
        fields(slot, "id start size")
        name = identifier(slot["id"])
        start, size = slot["start"], slot["size"]
        require(type(start) is int and type(size) is int and size > 0
                and base <= start < start + size <= base + capacity, f"slot outside flash: {name}")
        require(name not in slots, f"duplicate slot: {name}")
        for other, (left, right) in slots.items():
            require(start + size <= left or start >= right, f"overlapping slots: {name} and {other}")
        slots[name] = (start, start + size)
    return slots


def validate_idf_layout(root, registry, slots):
    # Check the IDF-generated download addresses and the actual partition binary.
    raw_args = input_path(root, ESP_ROOT + "flasher_args.json").read_bytes()
    args = json.loads(raw_args, object_pairs_hook=keys)
    expected = {hex(start): path[len(ESP_ROOT):] for path, start, _ in registry.values()}
    require(args.get("flash_files") == expected and args.get("flash_settings", {}).get("flash_size") == "2MB"
            and args.get("extra_esptool_args", {}).get("chip") == "esp32s3",
            "IDF flash metadata differs from registered board configuration")
    table = input_path(root, registry["partition-table"][0]).read_bytes()
    physical = {"bootloader": (0, 0x8000), "partition-table": (0x8000, 0x9000)}
    for offset in range(0, len(table), 32):
        entry = table[offset:offset + 32]
        if entry[:2] != b"\xaaP":  # partition entries have little-endian magic 0x50AA
            break
        label = entry[12:28].split(b"\0")[0].decode("ascii").replace("_", "-")
        start, size = int.from_bytes(entry[4:8], "little"), int.from_bytes(entry[8:12], "little")
        require(label not in physical, "duplicate IDF partition label")
        physical[label] = (start, start + size)
    require("factory" in physical and physical["factory"][0] == registry["app"][1]
            and slots == physical, "slot map differs from IDF generated partitions")
    return raw_args


def collect_images(target, registry, slots, root, members):
    images = target["images"]
    node = target["id"]
    require(isinstance(images, list), "missing target images")
    roles = set()
    used_slots = set()
    for image in images:
        fields(image, "role slot file sha256")
        role = identifier(image["role"])
        require(role in registry and role not in roles, f"unsupported image role on {node}: {role}")
        roles.add(role)
        registered_path, address, encoding = registry[role]
        slot = identifier(image["slot"])
        require(slot in slots and slot not in used_slots, f"unknown or reused image slot: {slot}")
        used_slots.add(slot)
        source = input_path(root, image["file"])
        require(image["file"] == registered_path, f"image not registered for {node}")
        data = source.read_bytes()
        require(hashlib.sha256(data).hexdigest() == image["sha256"], f"image digest mismatch: {node}")
        if encoding == "ihex16":
            start, end, count = hex_span(data)
        else:
            start, end, count = address, address + len(data), len(data)
        require(start == address and count > 0 and slots[slot][0] <= start < end <= slots[slot][1],
                f"image outside slot or incompatible link origin: {node}")
        member = f"images/{node}/{role}{source.suffix}"
        image.update(file=member, encoding=encoding, loaded_octets=count, start=start, end_exclusive=end)
        members[member] = data
    require(roles == registry.keys(), f"missing registered image roles: {node}")
    images.sort(key=lambda item: item["role"])


def require_image_routes(report):
    # These registered application images all bind the link transport to the
    # board's UART route. Check its resolved resources, including individual
    # claims that are equivalent to the route shorthand.
    catalog, digest = resources.read_catalog(resources.CATALOG)
    require(digest == report["catalog_sha256"], "board catalog changed during resource validation")
    boards = resources.indexed_catalog(catalog)
    for node, instance in report["instances"].items():
        _, _, routes = boards[instance["board"], instance["revision"]]
        require("link" in routes, f"{node}: reference image requires board route.link")
        for resource in routes["link"]:
            owner = instance["resources"].get(resource, {}).get("owner")
            require(owner == "transport",
                    f"{node}: reference image requires route.link resource {resource} "
                    f"with owner transport, found {owner!r}")


def package(manifest, root, output, resource_plan=None):
    product = json.loads(manifest.read_text(encoding="utf-8"), object_pairs_hook=keys)
    fields(product, "format product version targets")
    require(type(product["format"]) is int and product["format"] == 1, "unsupported product format")
    identifier(product["product"])
    require(isinstance(product["version"], str) and re.fullmatch(r"\d+\.\d+\.\d+", product["version"]),
            "expected a three-part product version")
    targets = product["targets"]
    require(isinstance(targets, list) and targets, "missing product targets")
    nodes = set()
    boards = set()
    members = {}
    root = root.resolve(strict=True)
    for target in targets:
        fields(target, "id board revision slots images")
        node = identifier(target["id"])
        require(node not in nodes, f"duplicate target: {node}")
        nodes.add(node)
        identity = (identifier(target["board"]), identifier(target["revision"]))
        require(identity in BOARDS and identity not in boards, f"unregistered or repeated board: {identity}")
        boards.add(identity)
        base, capacity, registry = BOARDS[identity]
        slots = slots_for(target, base, capacity)
        if identity == ESP_TARGET:
            original_args = validate_idf_layout(root, registry, slots)
            member = f"provenance/{node}/flasher_args.json"
            members[member] = original_args
            target["original_flasher_args"] = {"file": member, "sha256": hashlib.sha256(original_args).hexdigest()}
        collect_images(target, registry, slots, root, members)
        target["slots"].sort(key=lambda item: item["id"])
    require(boards == PRODUCTS.get(product["product"]), "incomplete or unknown reference product")
    targets.sort(key=lambda item: item["id"])
    if resource_plan is not None:
        report = resources.resolve(resource_plan)
        planned = {node: (item["board"], item["revision"]) for node, item in report["instances"].items()}
        requested = {item["id"]: (item["board"], item["revision"]) for item in targets}
        require(planned == requested, "resource plan identities differ from product targets")
        require_image_routes(report)
        member = "provenance/resources.json"
        data = (json.dumps(report, indent=2, sort_keys=True) + "\n").encode()
        members[member] = data
        product["resource_report"] = {"file": member, "sha256": hashlib.sha256(data).hexdigest()}
    product["purpose"] = "engineering-reference"
    members["product.json"] = (json.dumps(product, indent=2, sort_keys=True) + "\n").encode()
    require(output.suffix == ".zip", "expected a .zip output filename")
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as staging:
        pending = Path(staging) / "product.zip"
        with zipfile.ZipFile(pending, "w") as archive:
            for name, data in sorted(members.items()):
                info = zipfile.ZipInfo(name, (1980, 1, 1, 0, 0, 0))
                info.create_system = 3
                info.external_attr = 0o100644 << 16
                archive.writestr(info, data)
        os.replace(pending, output)
    return hashlib.sha256(output.read_bytes()).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, default=ROOT / "examples/product.json")
    parser.add_argument("--root", type=Path, default=ROOT, help="base directory for image input paths")
    parser.add_argument("--out", type=Path, default=ROOT / "build/product/robot-two-node.zip")
    parser.add_argument("--resource-plan", type=Path, help="validate and include board resource assignments")
    args = parser.parse_args()
    try:
        digest = package(args.manifest, args.root, args.out, resource_plan=args.resource_plan)
    except (OSError, ValueError) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 1
    print(f"PRODUCT {args.out} SHA256 {digest}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
