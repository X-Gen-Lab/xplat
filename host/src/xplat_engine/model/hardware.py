"""Shared validation for declared hardware facts and resource values."""
import re


def require(condition, message):
    if not condition:
        raise ValueError(message)

def obj(value, where):
    require(isinstance(value, dict), f"{where}: expected an object")
    return value

def fields(value, required, optional, where):
    obj(value, where)
    missing = set(required) - value.keys()
    unknown = value.keys() - set(required) - set(optional)
    require(not (missing or unknown), f"{where}: missing {sorted(missing)}, unknown {sorted(unknown)}")

def name(value, where):
    require(isinstance(value, str) and re.fullmatch(r"[a-z][a-z0-9]*(?:[._-][a-z0-9]+)*", value),
            f"{where}: invalid identifier {value!r}")
    return value

def integer(value, low, high, where):
    require(type(value) is int and low <= value <= high, f"{where}: expected integer {low}..{high}")
    return value

def scalar(value):
    return type(value) in (bool, int, str)

def tokens(value, where):
    require(isinstance(value, list) and all(isinstance(s, str) and s for s in value)
            and len(set(value)) == len(value), f"{where}: expected unique strings")
    return value

def definition(doc, kind, keys, optional, where):
    fields(doc, ("schema", "kind", "id", *keys), optional, where)
    require(type(doc["schema"]) is int and doc["schema"] == 1 and doc["kind"] == kind,
            f"{where}: expected {kind} schema 1")
    name(doc["id"], where)


def erase_boundaries(region):
    """Return byte offsets including the exclusive end. Never round out of a partition."""
    geometry = region.get("erase")
    require(region.get("usage") == "flash" and isinstance(geometry, list) and geometry,
            "expected flash erase geometry")
    capacity = integer(region["size"], 1, 2**64, "flash capacity")
    bank = offset = 0
    limits = {0}
    for group in geometry:
        fields(group, ("bank", "blocks", "bytes"), (), "erase group")
        bank = integer(group["bank"], max(1, bank), bank + 1, "erase bank")
        count = integer(group["blocks"], 1, 65536, "erase blocks")
        size = integer(group["bytes"], 1, capacity, "erase unit")
        end = offset + count * size
        require(end <= capacity and len(limits) + count <= 65537, "erase geometry exceeds flash or block limit")
        limits.update(range(offset + size, end + 1, size))
        offset = end
    require(offset == capacity, "erase geometry must cover the entire flash")
    return limits
