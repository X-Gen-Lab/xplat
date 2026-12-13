"""Verify linked images and the current, artifact-bound test attempt."""
from contextlib import nullcontext
import json
from pathlib import Path
import re
import zipfile

from xplat_engine.infrastructure.files import encoded, file_hash, file_lock, inventory, require, sha
from xplat_engine.model.build import (
    GENERATED_METADATA, IMAGE_FORMAT, IR_FORMAT, LOCK_FORMAT, OUTPUT_LOCK, TEST_PROOF,
    build_roots, check_budget, read_json, verify_input_digests,
)
from xplat_engine.model.cortex_image import load_image
from xplat_engine.model.manifest import ProjectError, identifier, read_object, unique_keys
from xplat_engine.verification.attempts import read_test_proof
from xplat_engine.verification.receipts import execution_identity, validate_report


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
    report = verified.get("test")
    require(report is not None, "tested generation has no result")
    return image, report, entry["attempt"]


def inspect_members(read_member, *, inventory_files=None):
    """Apply the same inventory, content and budget rules to directory and ZIP readers."""
    def document(name, data):
        value = json.loads(data, object_pairs_hook=unique_keys)
        require(isinstance(value, dict), f"expected an object in {name}")
        return value

    raw = read_member("manifest.json")
    manifest = document("manifest.json", raw)
    require(manifest.get("format") == IMAGE_FORMAT and isinstance(manifest.get("files"), dict),
            "unrecognized composition image inventory")
    files = manifest["files"]
    require({"platform.lock", "build-ir.json", "composition.json", "resources.json"} <= files.keys(),
            "incomplete composition image inventory")
    if inventory_files is not None:
        require(inventory_files == {**files, "manifest.json": sha(raw)},
                "tested generation does not match its archived files")
    metadata = {}
    payload = False
    for name, digest in files.items():
        require(isinstance(name, str) and Path(name).name == name and name not in {"", "..", "manifest.json"},
                f"missing or invalid image member: {name}")
        data = read_member(name)
        require(sha(data) == digest, f"image member digest mismatch: {name}")
        if name in GENERATED_METADATA:
            if name != "composition.json":
                metadata[name] = document(name, data)
        elif data:
            payload = True
    require(payload, "composition image contains no payload")
    ir, lock = metadata["build-ir.json"], metadata["platform.lock"]
    require(ir.get("format") == IR_FORMAT and lock.get("format") == LOCK_FORMAT and
            lock.get("plan_sha256") == files["build-ir.json"] == files["composition.json"] and
            lock.get("inputs") == ir.get("inputs"), "image lock or IR digest mismatch")
    usage = metadata["resources.json"]
    check_budget(ir, usage)
    if "layout" in ir.get("build", {}) or "cube" in ir:
        require({"app.elf", "app.bin", "app.hex"} <= files.keys(), "missing Cortex-M payload")
        observed = load_image(ir, read_member("app.elf"), read_member("app.bin"),
                              read_member("app.hex"), usage["sections"])
        require(all(usage.get(k) == v for k, v in observed.items()), "Cortex-M load report differs from ELF")
    if "test-result.json" in files:
        validate_report(metadata["test-result.json"], plan=ir, tools=lock.get("tools"), require_status=True)
        require(metadata["test-result.json"].get("execution") ==
                execution_identity(ir, files, lock["tools"].get("executor")), "test receipt does not match image")
    return {"ir": ir, "resources": usage, "manifest": manifest, "lock": lock,
            "test": metadata.get("test-result.json")}


def inspect_bundle(path):
    """Verify the selected image and any adjacent single-image ZIP."""
    def read_member(name):
        member = path / name
        require(member.is_file() and not member.is_symlink(),
                "missing or invalid image manifest" if name == "manifest.json"
                else f"missing or invalid image member: {name}")
        return member.read_bytes()

    inspected = inspect_members(read_member)
    expected = set(inspected["manifest"]["files"]) | {"manifest.json"}
    extras = {p.name for p in path.iterdir()} - expected
    if extras:
        name = inspected["ir"]["name"] + ".zip"
        require(extras == {name} and not (path / name).is_symlink(), "untracked files in composition image")
        try:
            with zipfile.ZipFile(path / name) as package_file:
                require(sorted(package_file.namelist()) == sorted(expected), "composition ZIP member mismatch")
                for member in expected:
                    require(sha(package_file.read(member)) == file_hash(path / member),
                            f"composition ZIP digest mismatch: {member}")
        except zipfile.BadZipFile as error:
            raise ValueError(f"invalid composition ZIP: {error}") from error
    return inspected


def inspect_output(out, project, platform_root, *, target=None, check_current=False):
    """Inspect one output and optionally bind qualification to the live inputs."""
    if out is None:
        if project is None:
            raise ProjectError("specify --out-dir or select a project")
        selected = target or read_object(project).get("target")
        identifier(selected, "target")
        out = project.parent / "build" / selected
    out = out.resolve()
    gate = out / OUTPUT_LOCK
    locked = check_current and gate.is_file()
    with file_lock(gate, shared=True) if locked else nullcontext():
        image = (out / "current").resolve()
        result = inspect_bundle(image)
        if check_current:
            result["test_current"] = locked and _is_current(out, image, result["ir"], project, platform_root)
    if project is not None:
        key = "project/" + project.name
        if result["ir"]["project_file"] != key or result["ir"]["inputs"].get(key) != file_hash(project):
            raise ProjectError("the selected output belongs to another project document")
    if target is not None and result["ir"]["target"] != target:
        raise ProjectError("the selected output belongs to another target")
    return result


def _is_current(out, image, plan, project, platform_root):
    try:
        if project is None:
            proof = read_test_proof(out / TEST_PROOF)
            project = Path(proof["owner"])
        qualified, _, _ = tested_image(out, project)
        roots = {"project": project.parent.resolve(), "platform": platform_root.resolve()}
        verify_input_digests(plan["inputs"], build_roots(plan, roots))
        if qualified == image:
            return True
        # A package adds an archive to an otherwise byte-identical tested generation.
        return (image.parent == out / "generations" and
                image.name == "image-" + sha(encoded(inventory(image))) and
                (image / (plan["name"] + ".zip")).is_file() and
                file_hash(qualified / "manifest.json") == file_hash(image / "manifest.json"))
    except (OSError, ValueError):
        return False
