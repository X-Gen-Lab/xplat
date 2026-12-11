"""Locate locked data and trusted probes for the link-v1 interoperability tests."""
import hashlib


def probe_file(plan, image, role, relative):
    expected = "platform/" + relative
    if plan["test"].get("files", {}).get(role) != expected:
        raise ValueError(f"{plan['test']['executor']} needs locked {role}: {expected}")
    path = image.parent / expected
    if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != plan["inputs"].get(expected):
        raise ValueError(f"missing or changed test input {expected}")
    return path
