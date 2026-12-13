#!/usr/bin/env python3
"""Import normalized CMSIS declarations for review without modifying the hardware catalog."""
import argparse
from pathlib import Path
import re
import sys
import xml.etree.ElementTree as ET
import zipfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "host/src"))

from xplat_engine.catalog.hardware import load_hardware
from xplat_engine.catalog.stm32 import PACKS, PROBES, package_identity
from xplat_engine.infrastructure.files import encoded, file_hash, require, sha
from xplat_engine.model.manifest import Inputs, read_object
from xplat_engine.model.native_sdk import source_sdk
from xplat_engine.model.sdk_manifest import read_catalog


def difference(expected, imported):
    return [dict(field=k, catalog=v, imported=imported.get(k)) for k, v in sorted(expected.items())
            if k not in imported or type(v) is not type(imported[k]) or imported[k] != v]


def device_facts(header):
    """Keep only literal definitions, never evaluate C expressions from upstream inputs."""
    facts = {}
    core = re.search(r'#include\s+"core_cm(\w+)\.h"', header)
    require(core, "missing CMSIS processor include")
    facts["cpu"] = "cortex-m" + core[1]
    for key, value in re.findall(r"\b(\w+)_IRQn\s*=\s*(-?\d+)", header):
        number = int(value)
        label = "irq." + (key.upper() if number < 0 else key)
        require(label not in facts, f"duplicate CMSIS interrupt {label}")
        facts[label] = number + 16
    for symbol, prop in [("__NVIC_PRIO_BITS", "nvic_priority_bits"), ("__MPU_PRESENT", "mpu"),
                         ("__FPU_PRESENT", "fpu"), ("__DCACHE_PRESENT", "dcache"),
                         ("__ICACHE_PRESENT", "icache"), ("__SAUREGION_PRESENT", "trustzone")]:
        match = re.search(rf"^\s*#define\s+{symbol}\s+(\d+)U?\b", header, re.M)
        if match:
            facts[prop] = int(match[1]) if prop == "nvic_priority_bits" else bool(int(match[1]))
    return facts


def pack_facts(path, pin, soc):
    require(file_hash(path) == pin["sha256"], f"{path.name}: CMSIS-Pack digest changed, review the new release")
    with zipfile.ZipFile(path) as pack:
        names = [key for key in pack.namelist() if key.endswith(".pdsc") and "/" not in key]
        require(len(names) == 1, "expected one root PDSC")
        pdsc = ET.fromstring(pack.read(names[0]))
        devices = [d for d in pdsc.findall(".//device") if d.get("Dname") == pin["device"]]
        require(len(devices) == 1, f"ambiguous or missing device {pin['device']}")
        parent = {child: obj for obj in pdsc.iter() for child in obj}
        current = devices[0]
        while current.find("debug[@svd]") is None:
            require(current in parent, "missing SVD reference")
            current = parent[current]
        key = current.find("debug[@svd]").get("svd").replace(chr(92), "/")
        svd_data = pack.read(key)
        svd = ET.fromstring(svd_data)
    require(svd.findtext("name", "").lower().rstrip("x") == soc["id"], "SVD identity differs")
    parts = sorted((int(m.get("start"), 0), int(m.get("size"), 0)) for m in devices[0].findall("memory")
                   if m.get("startup") == "1" or
                   ("flash" in m.get("name", "").lower() and m.get("default") == "1" and "alias" not in m.attrib))
    require(parts and all(a + size == b for (a, size), (b, _) in zip(parts, parts[1:])),
            f"{path.name}: missing or non-contiguous primary flash map")
    facts = {"flash.origin": parts[0][0], "flash.size": sum(size for _, size in parts)}
    bits = svd.findtext("cpu/nvicPrioBits")
    if bits:
        facts["nvic_priority_bits"] = int(bits)
    for irq in svd.findall(".//interrupt"):
        name = "irq." + irq.findtext("name", "")
        if name in soc["interrupts"]:
            vector = int(irq.findtext("value")) + 16
            require(facts.setdefault(name, vector) == vector, f"conflicting SVD definitions for {name}")
    require(any(k.startswith("irq.") for k in facts), "no matching SVD interrupts")
    return dict(url=pin["url"], sha256=pin["sha256"], device=pin["device"], svd=key,
                svd_version=svd.findtext("version"), svd_sha256=sha(svd_data), facts=facts)


def audit(hw, sdk, packs):
    soc = hw["soc"]
    part = hw["part"]["id"]
    root, identity = source_sdk(sdk, ROOT)
    require(part in identity["release"]["targets"], "SDK does not support the selected package")
    device = soc["capabilities"]["cmsis_device"]
    require(re.fullmatch(r"STM32[A-Z]\d{3}x[xA-Z]", device), "invalid CMSIS device name")
    header = root / "device/Include" / (device.lower() + ".h")
    text = header.read_text(encoding="utf-8-sig")
    facts = device_facts(text)
    caps = hw["core"]["capabilities"]
    expected = dict(soc["interrupts"], cpu=caps["cpu"], nvic_priority_bits=soc["capabilities"]["nvic_priority_bits"])
    for prop in ("fpu", "mpu", "dcache", "icache", "trustzone"):
        if caps[prop] or prop in facts:
            expected[prop] = caps[prop]
    changes = difference(expected, facts)
    result = dict(sdk=sdk, device=device, commit=identity["release"]["components"]["device"]["commit"],
                  header_sha256=file_hash(header), facts={k: facts.get(k) for k in expected}, differences=changes)
    pin = read_object(ROOT / PACKS)["parts"][part]
    binding = dict(abi_sha256=package_identity(hw),
                   probe_sha256=sha(encoded(read_object(ROOT / PROBES)["parts"][part])))
    changes.extend(difference({k: pin.get(k) for k in binding}, binding))
    result.update(binding)
    if packs:
        extra = pack_facts(packs / pin["url"].split("/")[-1], pin, soc)
        flash = hw["memory"]["flash"]
        expected.update({"flash.origin": flash["origin"], "flash.size": flash["size"]})
        diff = difference({k: expected[k] for k in extra["facts"]}, extra["facts"])
        reviewed = pin.get("reviewed_difference")
        if reviewed:
            row = {k: reviewed[k] for k in ("field", "imported", "catalog")}
            require(row in diff and reviewed["reason"], "stale CMSIS-Pack discrepancy decision")
            diff.remove(row)
            extra["reviewed_difference"] = reviewed
        extra["differences"] = diff
        result["pack"] = extra
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--packs", type=Path, help="also verify local Keil DFP files listed in stm32-packs.json")
    parser.add_argument("--sdk", help="limit to one installed STM32Cube release")
    args = parser.parse_args()
    boards = {}
    for path in sorted((ROOT / "platform/hardware/boards").glob("*/*.json")):
        board = read_object(path)
        if "part" in board:
            hw = load_hardware({}, {"board": board["id"], "revision": board["revision"]}, Inputs(ROOT, ROOT))
            boards[hw["part"]["id"]] = hw
    records = []
    for sdk, release in sorted(read_catalog(ROOT).items()):
        if not sdk.startswith("stm32cube-") or args.sdk and args.sdk != sdk:
            continue
        for part in release["targets"]:
            require(part in boards, f"no board references {part}")
            records.append(dict(part=part, **audit(boards[part], sdk, args.packs)))
    require(records, "no matching STM32Cube release")
    print(encoded(dict(schema=1, records=records)).decode(), end="")
    return int(any(row["differences"] or row.get("pack", {}).get("differences") for row in records))


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (ValueError, OSError, KeyError, ET.ParseError, zipfile.BadZipFile) as error:
        sys.exit(f"hardware import failed: {error}")
