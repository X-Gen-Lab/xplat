#!/usr/bin/env python3
"""Validate the two engineering update layouts and compare an actual ESP-IDF table."""
import argparse
import csv
import json
from pathlib import Path
import sys


ROOT = Path(__file__).resolve().parents[2]
CATALOG = ROOT / "platform/hardware/update-layouts.json"
G4 = "g474-copy-v1"
S3 = "s3-idf-ota-v1"
# The board identities and flash geometry are part of the versioned boot ABI.
GEOMETRY = {
    G4: ("nucleo-g474re", 0x08000000, 512 * 1024, 2048, 8),
    S3: ("esp32-s3-devkitc-1", 0, 2 * 1024 * 1024, 4096, 1),
}
ORDER = {
    G4: ("boot", "app", "staging", "meta-a", "meta-b", "reserve"),
    S3: ("boot", "partition-table", "nvs", "otadata", "ota-0", "ota-1", "reserve"),
}
IDF = {"nvs": ("data", "nvs"), "otadata": ("data", "ota"),
       "ota-0": ("app", "ota_0"), "ota-1": ("app", "ota_1")}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def unique(pairs):
    obj = {}
    for key, value in pairs:
        require(key not in obj, f"duplicate key {key}")
        obj[key] = value
    return obj


def load(path=CATALOG):
    data = json.loads(path.read_bytes(), object_pairs_hook=unique)
    require(isinstance(data, dict) and set(data) == {"schema", "profiles"}
            and type(data["schema"]) is int and data["schema"] == 1 and isinstance(data["profiles"], list),
            "invalid update catalog")
    for profile in data["profiles"]:
        validate(profile)
    require(len(data["profiles"]) == len(GEOMETRY) and {p["id"] for p in data["profiles"]} == GEOMETRY.keys(),
            "missing or duplicate engineering update profile")
    return data


def validate(profile):
    fields = ("id", "board", "revision", "flash_base", "flash_bytes", "erase_bytes", "program_bytes", "regions")
    require(isinstance(profile, dict) and set(profile) == set(fields), "invalid update profile")
    key = profile["id"]
    require(isinstance(key, str) and key in GEOMETRY and profile["revision"] == "update-contract-v1",
            "unknown update ABI")
    numbers = tuple(profile[field] for field in ("flash_base", "flash_bytes", "erase_bytes", "program_bytes"))
    require(all(type(n) is int for n in numbers) and (profile["board"], *numbers) == GEOMETRY[key],
            "board or flash geometry differs from the registered ABI")
    base, capacity, erase, _ = numbers
    rows = profile["regions"]
    require(isinstance(rows, list) and len(rows) == len(ORDER[key]), "missing flash region")
    regions = {}
    cursor = base
    for name, row in zip(ORDER[key], rows):
        require(isinstance(row, dict) and set(row) == {"name", "start", "size"} and row["name"] == name,
                f"missing or reordered region {name}")
        start, size = row["start"], row["size"]
        require(type(start) is int and type(size) is int and start == cursor and size > 0
                and start % erase == size % erase == 0, f"gap, overlap or erase alignment at {name}")
        cursor = start + size
        regions[name] = row
    require(cursor == base + capacity, "layout does not cover the physical flash")
    if key == G4:
        app, staging = regions["app"], regions["staging"]
        require(app["start"] == 0x08010000 and staging["start"] == 0x08044000
                and regions["meta-a"]["size"] == regions["meta-b"]["size"] == erase,
                "G474 link origin, staging or independent journal pages differ from the ABI")
    else:
        app, staging = regions["ota-0"], regions["ota-1"]
        require(regions["partition-table"]["start"] == 0x8000 and regions["nvs"]["start"] == 0x9000
                and regions["otadata"]["start"] == 0xe000 and regions["otadata"]["size"] == 2 * erase
                and app["start"] == 0x10000 and staging["start"] == 0x100000,
                "IDF boot, otadata or app offsets differ from the ABI")
    require(app["size"] == staging["size"], "paired slots must have equal capacity")
    report = {"profile": key, "board": profile["board"], "revision": profile["revision"],
              "app_start": app["start"], "slot_bytes": app["size"], "erase_bytes": erase}
    if key == G4:
        report.update(header_bytes=512, vector_start=app["start"] + 512, max_payload_bytes=app["size"] - 512)
    return report


def check_image(profile, payload_bytes, envelope_bytes=None):
    report = validate(profile)
    require(type(payload_bytes) is int and payload_bytes > 0, "invalid payload size")
    if envelope_bytes is not None:
        require(type(envelope_bytes) is int and envelope_bytes >= 0, "invalid envelope size")
        if profile["id"] == G4:
            require(envelope_bytes == report["header_bytes"], "raw G474 payload requires the 512-byte UFI1 envelope")
    total = payload_bytes + (envelope_bytes or 0)
    require(total <= report["slot_bytes"], "signed image exceeds slot capacity")
    return total


def native_rows(profile):
    require(validate(profile)["profile"] == S3, "ESP-IDF OTA profile required")
    return {r["name"].replace("-", "_"): (*IDF[r["name"]], r["start"], r["size"])
            for r in profile["regions"] if r["name"] in IDF}


def idf_csv(profile):
    lines = ["# Name,Type,SubType,Offset,Size,Flags"]
    for label, (kind, subtype, start, size) in native_rows(profile).items():
        lines.append(f"{label},{kind},{subtype},{start:#x},{size:#x},")
    return "\n".join(lines) + "\n"


def quantity(text):
    text = text.strip().lower()
    if text.endswith(("k", "m")):
        return int(text[:-1], 0) * {"k": 1024, "m": 1024 * 1024}[text[-1]]
    return int(text, 0)


def verify_idf(profile, path):
    actual = {}
    for raw in csv.reader(path.read_text().splitlines()):
        if not raw or not any(field.strip() for field in raw) or raw[0].lstrip().startswith("#"):
            continue
        row = [field.strip() for field in raw]
        require(len(row) in (5, 6) and (len(row) == 5 or not row[5]) and row[0] not in actual,
                "invalid or duplicate partition entry")
        actual[row[0]] = (row[1], row[2], quantity(row[3]), quantity(row[4]))
    require(actual == native_rows(profile), "ESP-IDF partition table differs from the registered update ABI")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", choices=GEOMETRY)
    parser.add_argument("--idf-csv", action="store_true", help="emit the native ESP-IDF CSV")
    parser.add_argument("--verify-idf", type=Path, help="compare a CSV from the native build")
    parser.add_argument("--image", type=Path, help="measure a firmware payload")
    parser.add_argument("--envelope-bytes", type=int, help="additional signed overhead for a raw payload")
    args = parser.parse_args(argv)
    try:
        require(args.profile or not (args.image or args.verify_idf or args.idf_csv), "select a profile")
        require(args.image or args.envelope_bytes is None, "select an image")
        reports = []
        for profile in load()["profiles"]:
            if args.profile and profile["id"] != args.profile:
                continue
            report = validate(profile)
            if args.verify_idf:
                verify_idf(profile, args.verify_idf)
            if args.image:
                report["encoded_bytes"] = check_image(profile, args.image.stat().st_size, args.envelope_bytes)
            if args.idf_csv:
                print(idf_csv(profile), end="")
                return 0
            reports.append(report)
        print(json.dumps(reports, indent=2))
    except (ValueError, OSError) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
