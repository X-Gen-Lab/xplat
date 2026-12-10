#!/usr/bin/env python3
"""Resolve explicit resource claims against a versioned engineering board catalog."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import sys


if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from xplat_engine.resource_claims import reserve


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "hardware" / "reference-boards.json"
EXAMPLE = ROOT / "examples" / "board-resources.json"


def require(condition, message):
    if not condition:
        raise ValueError(message)


def _read(path):
    def unique(pairs):
        result = {}
        for key, value in pairs:
            require(key not in result, f"duplicate field {key}")
            result[key] = value
        return result

    raw = Path(path).read_bytes()
    data = json.loads(raw, object_pairs_hook=unique)
    return data, hashlib.sha256(raw).hexdigest()


def read_document(path):
    data, digest = _read(path)
    require(isinstance(data, dict) and type(data.get("schema")) is int and data["schema"] == 1,
            f"unsupported resource schema in {path}")
    return data, digest


def read_catalog(path=CATALOG):
    """Project the package index into the schema-1 inventory used by older consumers."""
    from xplat_engine.devices import load_hardware
    from xplat_engine.manifest import Inputs
    data, digest = _read(path)
    if isinstance(data, dict) and type(data.get("schema")) is int and data["schema"] == 1:
        return data, digest
    fields(data, ("schema", "boards"))
    require(type(data["schema"]) is int and data["schema"] == 2 and isinstance(data["boards"], list),
            f"unsupported hardware index in {path}")
    root = Path(path).resolve().parents[1]
    inputs = Inputs(root, root)
    parts, boards = {}, []
    for ref in data["boards"]:
        fields(ref, ("id", "revision"))
        target = {"board": identifier(ref["id"]), "revision": identifier(ref["revision"])}
        model = load_hardware({}, target, inputs)
        soc, board = model["soc"], model["board"]
        resources = {*soc["pins"], *soc["dma"], *(key for key in soc["peripherals"] if key.startswith("uart."))}
        part = model.get("part", soc)["id"]
        parts[part] = {"resources": sorted(resources),
                            "timers": {key: cfg["channels"] for key, cfg in soc["timers"].items()}}
        routes = {key: [route["instance"], *route["pins"].values()] for key, route in board["routes"].items()
                  if route["instance"] in resources}
        boards.append(dict(ref, part=part, routes=routes))
    closure = json.dumps({"index": digest, "inputs": inputs.digests}, sort_keys=True).encode()
    return {"schema": 1, "parts": parts, "boards": boards}, hashlib.sha256(closure).hexdigest()


def fields(value, required, optional=()):
    require(isinstance(value, dict) and set(required) <= value.keys() <= set(required) | set(optional),
            f"expected fields {', '.join(required)}")


def identifier(value):
    require(isinstance(value, str) and re.fullmatch(r"[a-z][a-z0-9-]{0,47}", value),
            f"invalid identifier {value!r}")
    return value


def indexed_catalog(catalog):
    fields(catalog, ("schema", "parts", "boards"))
    require(isinstance(catalog["parts"], dict) and isinstance(catalog["boards"], list),
            "expected part and board catalog")
    parts = {}
    for part, model in catalog["parts"].items():
        identifier(part)
        fields(model, ("resources", "timers"))
        resources = model["resources"]
        require(isinstance(resources, list) and all(isinstance(name, str) and
                re.fullmatch(r"(gpio|uart|dma)\.[A-Za-z0-9_]+", name) for name in resources),
                f"invalid resources for {part}")
        all_resources = set(resources)
        require(len(all_resources) == len(resources) and isinstance(model["timers"], dict),
                f"duplicate resources or invalid timers for {part}")
        for timer, channels in model["timers"].items():
            require(re.fullmatch(r"[A-Za-z0-9_]+", timer) and isinstance(channels, list) and channels
                    and all(isinstance(ch, str) and re.fullmatch(r"[A-Za-z0-9_]+", ch) for ch in channels)
                    and len(set(channels)) == len(channels), f"invalid timer {timer} on {part}")
            all_resources.add("timer." + timer)
            all_resources.update(f"timer.{timer}.{channel}" for channel in channels)
        parts[part] = all_resources
    boards = {}
    for board in catalog["boards"]:
        fields(board, ("id", "revision", "part", "routes"))
        key = (identifier(board["id"]), identifier(board["revision"]))
        part = identifier(board["part"])
        require(key not in boards and part in parts and isinstance(board["routes"], dict),
                f"invalid board identity, part or routes {key}")
        for route, resources in board["routes"].items():
            identifier(route)
            require(isinstance(resources, list) and resources and all(isinstance(name, str) and
                    name in parts[part] and not name.startswith("timer.") for name in resources)
                    and len(set(resources)) == len(resources), f"invalid route {key} {route}")
        boards[key] = (part, parts[part], board["routes"])
    return boards


def resolve(path, catalog_file=CATALOG):
    catalog, catalog_hash = read_catalog(catalog_file)
    boards = indexed_catalog(catalog)
    plan, plan_hash = read_document(path)
    fields(plan, ("schema", "instances"))
    require(isinstance(plan["instances"], list) and plan["instances"], "missing board instances")
    instances = {}
    for instance in plan["instances"]:
        fields(instance, ("id", "board", "revision", "claims"))
        node = identifier(instance["id"])
        require(node not in instances, f"duplicate board instance {node}")
        key = identifier(instance["board"]), identifier(instance["revision"])
        require(key in boards, f"{node}: unknown board revision {key}")
        part, available, routes = boards[key]
        allocations, timers = {}, {}
        require(isinstance(instance["claims"], list), f"{node}: expected claims list")
        for claim in instance["claims"]:
            fields(claim, ("resource", "owner"), ("frequency_hz",))
            owner, name = identifier(claim["owner"]), claim["resource"]
            require(isinstance(name, str), f"{node}: invalid resource name")
            if name.startswith("route."):
                route = name.removeprefix("route.")
                require(route in routes, f"{node}: unknown resource {name}")
                names = routes[route]
            else:
                require(name in available, f"{node}: unknown resource {name}")
                names = [name]
            if "frequency_hz" in claim:
                require(type(claim["frequency_hz"]) is int, f"{node} {name}: expected integer frequency_hz")
            for resource in names:
                reserve(node, resource, owner, claim.get("frequency_hz"), allocations, timers)
        instances[node] = {"board": key[0], "revision": key[1], "part": part, "resources": allocations}
    return {"schema": 1, "catalog_sha256": catalog_hash, "plan_sha256": plan_hash, "instances": instances}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plan", type=Path, default=EXAMPLE)
    parser.add_argument("--catalog", type=Path, default=CATALOG)
    args = parser.parse_args(argv)
    try:
        print(json.dumps(resolve(args.plan, args.catalog), indent=2, sort_keys=True))
    except (OSError, ValueError) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
