"""Replay the XP-023 Host integration scenario and optionally save its journal."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import tempfile

from .scenarios import run_rollout, run_telemetry
from .simulator import HostFleet


def reference_product():
    source = Path(__file__).resolve().parents[4] / "examples/product-three-node.json"
    raw = source.read_bytes()
    manifest = json.loads(raw)
    role_ids = {"remote": "sensor", "chassis": "controller", "gateway": "gateway"}
    targets = {target["id"]: target for target in manifest["targets"]}
    if len(manifest["targets"]) != len(role_ids) or set(targets) != set(role_ids.values()):
        raise ValueError("Host scenario requires the three reference product nodes")
    return {"product": manifest["product"], "reference_version": manifest["version"],
            "manifest_sha256": hashlib.sha256(raw).hexdigest(),
            "roles": {role: {"product_node": node, "board": targets[node]["board"]}
                      for role, node in role_ids.items()}}


def demonstrate():
    reference = reference_product()
    with HostFleet() as fleet:
        telemetry = run_telemetry(fleet)
        rollout = run_rollout(fleet)
        return {"format": 1, "environment": "Linux Host instances", "reference": reference,
                "telemetry": telemetry, "rollout": rollout, "trace": fleet.trace}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--trace", type=Path, help="save full JSON wire and transaction journal")
    args = parser.parse_args()
    result = demonstrate()
    if args.trace:
        args.trace.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=args.trace.parent, delete=False) as staged:
            path = Path(staged.name)
            try:
                staged.write((json.dumps(result, indent=2) + "\n").encode())
                staged.flush()
                os.replace(path, args.trace)
            finally:
                path.unlink(missing_ok=True)
    print(json.dumps({key: value for key, value in result.items() if key != "trace"}, indent=2))


if __name__ == "__main__":
    main()
