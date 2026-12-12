"""Identify the reviewed third-party notices required by selected product inputs."""
import json
from pathlib import PurePosixPath
import re

from xplat_engine.infrastructure.files import require, sha


def gnu_linked_files(tools, link_map):
    loaded = {PurePosixPath(p).name for p in re.findall(r"^LOAD (.+)$", link_map, re.M)}
    selected = set(re.findall(r"([^\s/()]+\.a)\([^()]+\)", link_map))
    runtime = {PurePosixPath(p).name for p in tools["runtime_files"]}
    return runtime & (selected | {name for name in loaded if name.endswith(".o")})


def sdcc_linked_objects(link_map):
    return {obj: lib for lib, obj in re.findall(r"^sdcc-lib/([\w.-]+\.lib)\s+\[ ([\w.-]+\.rel) \]", link_map, re.M)}


def validate_image_notices(read_notice, image, plan, lock, link_map, notices):
    required = set()
    sdk = plan["build"].get("source_sdk")
    if sdk and sdk.get("adapter") == "stm32cube":
        catalog = json.loads(read_notice("Cube-Notices.json"))
        for device in sdk["identity"]["release"]["components"].values():
            digest = device["license"]["sha256"]
            require(digest in catalog and sha(catalog[digest].encode()) == digest,
                    f"{image}: missing SDK notice for {device['source']}")
        required.add("Cube-Notices.json")
    if plan.get("archives"):
        sources = json.loads(read_notice("source-archive-notices.json"))
        for archive in plan["archives"]:
            if archive["sha256"] in sources:
                remaining = set(archive["members"])
                for rule in sources[archive["sha256"]]:
                    if set(archive["members"]).intersection(rule["members"]):
                        required.update(rule["notices"])
                        remaining.difference_update(rule["members"])
                require(not remaining, f"{image}: archive members lack reviewed notice terms: {', '.join(sorted(remaining))}")

    tools = lock["tools"]
    backend = plan["build"]["backend"]
    if backend == "gnu":
        linked = gnu_linked_files(tools, link_map)
        if "libgcc.a" in linked:
            required.update(("GPL-3.txt", "GCC-runtime-exception.txt"))
        if tools["compiler_target"] == "avr" and linked - {"libgcc.a"}:
            required.add("avr-libc.txt")
    if backend == "sdcc":
        objects = sdcc_linked_objects(link_map)
        inventory = json.loads(read_notice("SDCC-MCS51-runtime.json"))
        for obj, lib in objects.items():
            matching = [r for r in inventory["versions"] if lib in r["libraries"] and
                        tools["libraries"].get(lib) == r["libraries"][lib]]
            require(matching, f"{image}: SDCC runtime archive lacks reviewed notice terms: {lib}")
            require(any(r["objects"].get(obj, {}).get("library") == lib for r in matching),
                    f"{image}: SDCC object lacks reviewed notice terms: {lib}({obj})")
            required.update(("SDCC-MCS51-runtime.json", *inventory["license_texts"]))

    missing = sorted(name for name in required if notices.get(name) != sha(read_notice(name)))
    require(not missing, f"{image}: product must include the reviewed notices from @xplat/licenses/: {', '.join(missing)}")
