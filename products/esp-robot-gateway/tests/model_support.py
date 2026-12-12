"""Runtime checks for trusted, caller-selected local model generations."""
from hashlib import sha256
import importlib.util
import json


def check(condition, problem):
    if not condition:
        raise RuntimeError(problem)


def check_generation(folder, source_hash, *, source="project/gateway/gateway.c"):
    """Check file consistency of a trusted local XPlat build before use."""
    manifest = json.loads((folder / "manifest.json").read_bytes())
    check(manifest["format"] == "xplat-build-image-v2", "unexpected image format")
    required = {"app.elf", "platform.lock", "build-ir.json", "link.map"}
    check(required <= manifest["files"].keys(), "generation is incomplete")
    for name, expected in manifest["files"].items():
        file = folder / name
        check(file.name == name and not file.is_symlink() and sha256(file.read_bytes()).hexdigest() == expected,
              f"invalid image member {name}")
    ir = json.loads((folder / "build-ir.json").read_bytes())
    check(ir["inputs"][source] == source_hash, f"different input {source}")
    return manifest["files"]["app.elf"]


def load_probe(path):
    spec = importlib.util.spec_from_file_location("qemu_probe", path)
    model = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(model)
    return model
