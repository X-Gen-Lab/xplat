"""Verify linked images and the current, artifact-bound test attempt."""
from pathlib import Path
import re
import zipfile

from xplat_engine.infrastructure.files import encoded, file_hash, inventory, require, sha
from xplat_engine.model.build import (
    GENERATED_METADATA, IMAGE_FORMAT, IR_FORMAT, LOCK_FORMAT, TEST_PROOF, check_budget, read_json,
)
from xplat_engine.verification.attempts import read_test_proof
from xplat_engine.verification.receipts import validate_report


def tested_image(out, owner=None):
    """Read the current qualification while the caller holds this output's lock."""
    entry = read_test_proof(out / TEST_PROOF, owner)
    generation = entry.get("image", "")
    require(isinstance(generation, str) and re.fullmatch(r"image-[a-f0-9]{64}", generation),
            "invalid tested image identity")
    image = out / "generations" / generation
    require(image.is_dir() and not image.is_symlink(), "missing tested image generation")
    verified = inspect_bundle(image)
    require(generation == "image-" + sha(encoded(inventory(image))), "tested image generation differs")
    require(file_hash(out / "platform.lock") == file_hash(image / "platform.lock"),
            "tested image belongs to a different lock")
    require(file_hash(out / "build-ir.json") == verified["lock"]["plan_sha256"],
            "tested image belongs to a different build IR")
    report = read_json(image / "test-result.json")
    validate_report(report, plan=verified["ir"], require_status=True)
    return image, report, entry["attempt"]


def inspect_bundle(path):
    """Verify the selected image, its frozen IR, lock and resource report before reporting them."""
    manifest_path = path / "manifest.json"
    require(manifest_path.is_file() and not manifest_path.is_symlink(), "missing or invalid image manifest")
    manifest = read_json(manifest_path)
    require(manifest.get("format") == IMAGE_FORMAT and isinstance(manifest.get("files"), dict),
            "unrecognized composition image inventory")
    files = manifest["files"]
    require({"platform.lock", "build-ir.json", "composition.json", "resources.json"} <= files.keys(),
            "incomplete composition image inventory")
    for name, digest in files.items():
        require(isinstance(name, str) and Path(name).name == name and name != "manifest.json"
                and not (path / name).is_symlink() and (path / name).is_file(),
                f"missing or invalid image member: {name}")
        require(file_hash(path / name) == digest, f"image member digest mismatch: {name}")
    require(any(name not in GENERATED_METADATA and (path / name).stat().st_size for name in files),
            "composition image contains no payload")
    ir = read_json(path / "build-ir.json")
    lock = read_json(path / "platform.lock")
    require(ir.get("format") == IR_FORMAT and lock.get("format") == LOCK_FORMAT and
            lock.get("plan_sha256") == files["build-ir.json"] == files["composition.json"] and
            lock.get("inputs") == ir.get("inputs"), "image lock or IR digest mismatch")
    expected = set(files) | {"manifest.json"}
    extras = {p.name for p in path.iterdir()} - expected
    if extras:
        name = ir["name"] + ".zip"
        require(extras == {name} and not (path / name).is_symlink(), "untracked files in composition image")
        with zipfile.ZipFile(path / name) as package_file:
            require(sorted(package_file.namelist()) == sorted(expected), "composition ZIP member mismatch")
            for member in expected:
                require(sha(package_file.read(member)) == file_hash(path / member),
                        f"composition ZIP digest mismatch: {member}")
    usage = read_json(path / "resources.json")
    check_budget(ir, usage)
    if "test-result.json" in files:
        validate_report(read_json(path / "test-result.json"))
    return {"ir": ir, "resources": usage, "manifest": manifest, "lock": lock}
