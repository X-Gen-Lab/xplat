"""Typed declaration origin and validation shared by target and module consumers."""
from dataclasses import dataclass
from pathlib import Path

from xplat_engine.model.manifest import ProjectError, fields, identifier, strings


@dataclass
class Declaration:
    origin: str
    key: str
    path: Path
    data: dict

def declaration(inputs, name, origin, directory, owner):
    origin, key, path = inputs.reference(name, origin, directory, owner)
    return Declaration(origin, key, path, inputs.document(key, path))

def abi_properties(values, owner):
    if not isinstance(values, dict):
        raise ProjectError(f"{owner}: abi must be an object")
    for name, value in values.items():
        identifier(name, owner)
        if isinstance(value, list):
            strings(value, f"{owner} {name}")
        elif type(value) not in (bool, int, str):
            raise ProjectError(f"{owner}: invalid ABI property {name}")

def incompatible_abi(requires, abi):
    for key, expected in sorted(requires.items()):
        actual = abi.get(key)
        matched = (isinstance(actual, list) and set(expected) <= set(actual)
                   if isinstance(expected, list) else type(actual) is type(expected) and expected == actual)
        if not matched:
            return f"ABI {key} requires {expected!r}, target offers {actual!r}"
    return None

def hardware_claims(data, owner):
    claims = data.get("hardware_claims", [])
    if not isinstance(claims, list):
        raise ProjectError(f"{owner}: hardware_claims must be a list")
    for claim in claims:
        fields(claim, {"resource"}, f"{owner} hardware_claims", {"frequency_hz", "requires", "source", "request"})

def test_plan(spec, owner):
    if not isinstance(spec, dict) or "executor" not in spec:
        raise ProjectError(f"{owner}: test must declare an executor (or null)")
    if spec["executor"] is not None:
        identifier(spec["executor"], f"{owner} executor")
