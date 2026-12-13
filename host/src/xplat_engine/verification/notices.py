"""Identify the reviewed third-party notices required by selected product inputs."""
import json
from pathlib import PurePosixPath
import re

from xplat_engine.infrastructure.files import require, sha
from xplat_engine.infrastructure.toolchain import elf_allocated_rows
from xplat_engine.model.flash import validate_image


_CONTRIBUTION = re.compile(
    r"\s+(?:\S+\s+)?(0x[\da-fA-F]+)\s+(0x[\da-fA-F]+)\s+"
    r"(?:(\S+\.a)\(([^()]+)\)|(\S+\.o))\s*$")


def linked_inputs(link_map, elf):
    """One retained contribution per input member, cross-checked against its ELF section."""
    sections = {}
    for name, row in elf_allocated_rows(elf):
        sections.setdefault(name, []).append((row["vma"], row["vma"] + row["size"]))
    result = {}
    merged, label = set(), ""
    section = None
    active = False
    for line_number, line in enumerate(link_map.splitlines(), 1):
        if line == "Linker script and memory map":
            active = True
        elif active and line and not line[0].isspace():
            section = line.split()[0]
        elif active and section in sections:
            if line.startswith(" ."):
                label = line.split()[0]
            elif not line.lstrip().startswith("0x"):
                label = ""
            match = _CONTRIBUTION.fullmatch(line)
            if not match:
                continue
            address, size = int(match[1], 16), int(match[2], 16)
            if not size:
                continue
            ranges = sections[section]
            owners = sum(start <= address and address + size <= end for start, end in ranges)
            # GNU ld prints pre-merge lengths for pooled strings. These rows alone
            # cannot prove a retained member, even if the start is in the section.
            pooled = re.search(r"\.str\d+\.\d+$", label)
            label = ""
            if not owners and pooled and any(
                    start <= address <= end for start, end in ranges):
                merged.add((match[3] or match[5], match[4] or match[5]))
                continue
            require(owners == 1,
                    f"link map line {line_number} outside allocated ELF section {section}")
            members = result.setdefault(match[3] or match[5], {})
            members.setdefault(match[4] or match[5], dict(line=line_number, section=section,
                                                          address=hex(address), size=size))
    require(all(member in result.get(path, {}) for path, member in merged),
            "pooled string without independent retained contribution")
    require(result, "no retained linker inputs match the allocated ELF sections")
    return result


def _idf_origin(path, plan, tools, boot):
    name = PurePosixPath(path).name
    if path.startswith("/XPLAT_TOOLCHAIN/"):
        files = tools["compiler_runtime_files"]
        matches = [key for key in files if path.endswith("/" + key)]
        require(matches or not path.endswith("/no-rtti/" + name), f"unlocked compiler runtime: {path}")
        key = max(matches, key=len) if matches else "default/" + name
        require(key in files, f"unlocked compiler runtime: {path}")
        terms = []
        if re.fullmatch(r"lib[cmg](_nano)?\.a", name):
            terms = ["share/licenses/newlib/COPYING.NEWLIB"]
        elif name == "libgcc.a":
            terms = ["share/licenses/gcc/COPYING3", "share/licenses/gcc/COPYING.RUNTIME"]
        return dict(origin="toolchain", runtime=key, sha256=files[key], terms=terms)
    if path.startswith("/XPLAT_SDK/"):
        return dict(origin="esp-idf", source=path.removeprefix("/XPLAT_SDK/"), terms=["LICENSE"])
    require(path.startswith("esp-idf/"), f"unclassified ESP-IDF link input: {path}")
    component = path.split("/")[1]
    project = plan["esp_idf"]["components"]
    if boot and component in ("main", "micro-ecc"):
        source = "components/bootloader/subproject/" + ("main" if component == "main" else "components/micro-ecc")
        return dict(origin="esp-idf", source=source, terms=["LICENSE"])
    if not boot and component in project:
        return dict(origin="project", component=component, sources=project[component]["sources"])
    source = "components/" + component
    terms = ["LICENSE"]
    if component == "newlib":
        terms.append("components/newlib/COPYING.NEWLIB")
    return dict(origin="esp-idf", source=source, terms=terms)


def idf_link_notice(plan, lock, link_map, elf, *, boot=False):
    """Document observed inputs independently of whether redistribution is permitted."""
    tools = lock["tools"]
    require(plan["build"]["config"]["sdk_commit"] == tools["sdk"]["commit"], "ESP-IDF SDK identity mismatch")
    inputs = {path: dict(_idf_origin(path, plan, tools, boot), members=members)
              for path, members in linked_inputs(link_map, elf).items()}
    return dict(format="xplat-idf-linked-inputs-v1", sdk=tools["sdk"], compiler=tools["sdk_toolchain"],
                elf_sha256=sha(elf), map_sha256=sha(link_map.encode()), inputs=inputs,
                license_concluded="NOASSERTION", public_distribution="BLOCKED",
                attribution="Term paths refer to the selected SDK or compiler tree. Review per-file rights before distribution.")


def linked_notices(image, plan, read):
    if plan["build"].get("config", {}).get("framework") == "esp-idf":
        lock = json.loads(read("platform.lock"))
        for role, name in (("app", "link.map"), ("bootloader", "bootloader.map")):
            boot = role == "bootloader"
            elf, binary = read(role + ".elf"), read(role + ".bin")
            require(len(binary) >= 24, f"missing {role} image header")
            validate_image(binary, int.from_bytes(binary[12:14], "little"), spi_header=binary[2:4],
                           app_elf_sha256=None if boot else sha(elf), boot_elf=elf if boot else None)
            record = idf_link_notice(plan, lock, read(name).decode(), elf, boot=boot)
            key = image + (".bootloader" if boot else "")
            yield f"notices/{key}.linked.json", dict(record, role=role, binary_sha256=sha(binary))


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
