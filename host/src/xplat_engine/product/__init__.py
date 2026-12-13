"""Compose named board images into one reproducible product package."""
from contextlib import ExitStack
from io import BytesIO
import json
import os
from pathlib import Path
import re
import tempfile
from zipfile import BadZipFile, ZIP_STORED, ZipFile, ZipInfo

from xplat_engine.verification.attempts import (
    begin_test,
    complete_test,
    invalidate_test,
    read_test_proof,
    revoke_test_outputs,
)
from xplat_engine.infrastructure.files import (
    file_lock,
    publish as _atomic,
    require as _require,
    sha as _digest,
)
from xplat_engine.model.build import BuildRequest, IR_FORMAT, LOCK_FORMAT, build_roots, verify_input_digests
from xplat_engine.product.manifest import _manifest_path, declared_product_id, load_product
from xplat_engine.verification.images import inspect_members
from xplat_engine.verification.receipts import validate_report
from xplat_engine.verification.notices import linked_notices, validate_image_notices

PRODUCT_LOCK = "xplat-product-lock-v2"
LOCK_FORMATS = {"xplat-product-lock-v1", PRODUCT_LOCK}
HISTORICAL_IMAGE_FORMATS = ("xplat-build-ir-v1", "xplat-build-lock-v2")

PRODUCT_RECEIPT = "xplat-product-build-v2"
PRODUCT_PROOF = ".xplat-product-test.json"
PRODUCT_LOCK_FILE = ".xplat-product.lock"


def canonical_json(value):
    """Encode the stable product and inventory JSON used by delivery verification."""
    body = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return (body + "\n").encode()


def _run(row, project_file, root, image_dir, command, *, locked=True):
    from xplat_engine.build import run
    args = BuildRequest(command=command, target=row["target"], profile=row["profile"],
                              out_dir=image_dir, locked=locked)
    return run(args, _manifest_path(row["project"], project_file, root), root)


def _identity(ir, row):
    for field in ("board", "revision", "target", "profile", "image"):
        _require(ir.get(field) == row[field], f"{row['id']}: {field} needs {row[field]!r}, IR has {ir.get(field)!r}")


def _configuration(row, directory):
    ir = (directory / "build-ir.json").read_bytes()
    _identity(json.loads(ir), row)
    return {"id": row["id"], "ir_sha256": _digest(ir), "lock_sha256": _digest((directory / "platform.lock").read_bytes())}


def _verify_inputs(path, root, store, product, rows, lock):
    """Revisit every member together immediately before committing product state."""
    for row, expected in zip(rows, lock["images"], strict=True):
        directory = store / row["id"]
        _require(_configuration(row, directory) == expected, f"{row['id']}: image lock mismatch")
        owner = _manifest_path(row["project"], path, root)
        plan = json.loads((directory / "build-ir.json").read_bytes())
        _require(plan["project_file"] == "project/" + owner.name, f"{row['id']}: project changed")
        verify_input_digests(plan["inputs"], build_roots(plan, {"project": owner.parent, "platform": root}))
    for name, ref in product.get("notices", {}).items():
        data = _manifest_path(ref, path, root).read_bytes()
        _require(_digest(data) == lock["notices"][name], f"product notice changed: {name}")
    _require(_digest(path.read_bytes()) == lock["product_sha256"], "product descriptor changed during operation")


def _lock_members(stack, rows, store):
    from xplat_engine.build.artifacts import output_lock
    for row in rows:
        stack.enter_context(output_lock(store / row["id"], shared=True))


def _configure(path, root, out, product_hash, product, rows, notices):
    store = out / "configurations"
    store.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out) as work:
        stage = Path(work) / "images"
        stage.mkdir()
        images = []
        for row in rows:
            image_dir = stage / row["id"]
            _run(row, path, root, image_dir, "configure", locked=False)
            images.append(_configuration(row, image_dir))
        lock = {"format": PRODUCT_LOCK, "product_sha256": product_hash,
                "descriptor_sha256": _digest(canonical_json(product)), "images": images}
        if notices:
            lock["notices"] = notices
        raw = canonical_json(lock)
        dest = store / _digest(raw)
        if not dest.exists():
            stage.rename(dest)
        with ExitStack() as held:
            _lock_members(held, rows, dest)
            _verify_inputs(path, root, dest, product, rows, lock)
            _atomic(out / "product.lock", raw)


def _image_identity(files):
    return _digest(canonical_json({name: value for name, value in files.items()
                             if name not in {"manifest.json", "test-result.json"}}))


def _zip_file(archive, name, data):
    info = ZipInfo(name, (1980, 1, 1, 0, 0, 0))
    info.create_system = 3
    info.external_attr = 0o100644 << 16
    archive.writestr(info, data, compress_type=ZIP_STORED)


def verify_snapshot(archive_path, raw_lock, canonical_product, rows, reference, *, read_notice=None, issuing=False):
    """Check the closed member set against the local build receipt and frozen IR."""
    receipt = json.loads(reference)
    _require(isinstance(receipt, dict) and receipt.get("format") in {"xplat-product-build-v1", PRODUCT_RECEIPT},
             "unexpected product build inventory")
    current = receipt["format"] == PRODUCT_RECEIPT
    _require(receipt.get("lock_sha256") == _digest(raw_lock), "build inventory belongs to another product lock")
    try:
        with ZipFile(archive_path) as archive:
            expected = {"product.lock", "product.json", "inventory.json"}
            _require(archive.read("product.lock") == raw_lock and archive.read("product.json") == canonical_product,
                     "product archive identity or lock mismatch")
            _require(archive.read("inventory.json") == reference, "product inventory differs from the build receipt")
            lock = json.loads(raw_lock)
            _require(lock.get("format") in LOCK_FORMATS, "unknown product lock format")
            notices = lock.get("notices", {})
            _require(isinstance(notices, dict) and notices.keys() == json.loads(canonical_product).get("notices", {}).keys(),
                     "product notice inventory differs from descriptor")
            for name, digest in notices.items():
                entry = "notices/" + name
                data = archive.read(entry)
                _require(data.strip() and _digest(data) == digest, f"product notice digest mismatch: {name}")
                expected.add(entry)
            configs = lock["images"]
            keys = [row["id"] for row in rows]
            _require([c["id"] for c in configs] == keys and set(receipt["images"]) == set(keys), "product image identity mismatch")
            _require(set(receipt.get("verification", {})) == set(keys), "every image needs a successful execution test")
            for row, config in zip(rows, configs):
                key = row["id"]
                files = receipt["images"][key]
                observation = receipt.get("verification", {}).get(key)
                _require(isinstance(observation, dict), f"{key}: missing test evidence")
                _require(files.get("build-ir.json") == config["ir_sha256"] and
                         files.get("platform.lock") == config["lock_sha256"], f"{key}: image lock differs")
                plan = json.loads(archive.read(f"images/{key}/build-ir.json"))
                _identity(plan, row)
                image_lock = json.loads(archive.read(f"images/{key}/platform.lock"))
                _require(image_lock.get("plan_sha256") == config["ir_sha256"], f"{key}: lock is not bound to this IR")
                version = plan.get("format"), image_lock.get("format")
                historical = not issuing and version == HISTORICAL_IMAGE_FORMATS
                if historical:
                    validate_report(observation.get("report"), require_status=current, historical=True)
                else:
                    _require(current and lock["format"] == PRODUCT_LOCK and version == (IR_FORMAT, LOCK_FORMAT),
                             f"{key}: unsupported image and product evidence formats")
                    for entry, data in linked_notices(key, plan, lambda name: archive.read(f"images/{key}/{name}")):
                        _require(entry not in expected and archive.read(entry) == canonical_json(data),
                                 f"{key}: linked notice mismatch")
                        expected.add(entry)
                    _require(isinstance(plan.get("inputs"), dict) and image_lock.get("inputs") == plan["inputs"],
                             f"{key}: inconsistent frozen inputs")
                    inspect_members(lambda name: archive.read(f"images/{key}/{name}"), inventory_files=files)
                    validate_report(observation.get("report"), require_status=True, plan=plan, tools=image_lock["tools"])
                _require(observation["inputs"] == _image_identity(files) and
                         observation["level"] == observation["report"]["level"], f"{key}: invalid test image binding")
                if issuing or lock["format"] == PRODUCT_LOCK:
                    _require(read_notice is not None, "missing reviewed product notice source")
                    link_map = archive.read(f"images/{key}/link.map").decode() if "link.map" in files else ""
                    validate_image_notices(read_notice, key, plan, image_lock, link_map, notices)
                for name, sha in files.items():
                    _require(name == Path(name).name and name not in {".", ".."}, f"unexpected file name: {name}")
                    entry = "images/" + key + "/" + name
                    expected.add(entry)
                    if historical:
                        _require(_digest(archive.read(entry)) == sha, f"{entry}: digest mismatch")
                if current:
                    report_bytes = archive.read(f"images/{key}/test-result.json")
                    manifest = json.loads(archive.read(f"images/{key}/manifest.json"))
                    _require(json.loads(report_bytes) == observation["report"] and
                             _digest(report_bytes) == files.get("test-result.json") and
                             manifest.get("files") == {name: digest for name, digest in files.items() if name != "manifest.json"},
                             f"{key}: tested generation does not match its archived files")
            names = archive.namelist()
            _require(len(names) == len(set(names)) and set(names) == expected, "unexpected or duplicate product member")
    except (BadZipFile, KeyError) as error:
        raise ValueError(f"invalid product archive: {error}") from error


def _publish_package(out, name, draft, receipt):
    """Advance the archive and its verification receipt together for this product version."""
    result = out / (name + ".zip")
    alias = Path("packages") / name / "product.zip"
    _require(not os.path.lexists(result) or result.is_symlink() and result.readlink() == alias,
             "product package path already in use")
    store = out / "packages"
    store.mkdir(exist_ok=True)
    generations = store / "generations"
    generations.mkdir(exist_ok=True)
    dest = generations / _digest(draft.read_bytes())
    if not dest.exists():
        candidate = draft.parent / "release"
        candidate.mkdir()
        draft.rename(candidate / "product.zip")
        (candidate / "receipt.json").write_bytes(receipt)
        candidate.rename(dest)
    else:
        _require((dest / "receipt.json").read_bytes() == receipt and
                 _digest((dest / "product.zip").read_bytes()) == dest.name, "damaged product generation")
    if not os.path.lexists(result):
        result.symlink_to(alias)
    pointer = draft.parent / "publish"
    pointer.symlink_to(Path("generations") / dest.name)
    os.replace(pointer, store / name)
    return result


def _verify_archive(path, expected, canonical, rows, read_notice, reference=None):
    _require(isinstance(expected, str) and re.fullmatch(r"[a-fA-F0-9]{64}", expected), "invalid SHA-256")
    raw_archive = path.read_bytes()
    _require(_digest(raw_archive) == expected.lower(), "archive digest mismatch")
    archive = BytesIO(raw_archive)
    try:
        with ZipFile(archive) as bundle:
            raw, receipt = bundle.read("product.lock"), bundle.read("inventory.json")
        config = json.loads(raw)
        _require(config.get("format") in LOCK_FORMATS and config.get("descriptor_sha256") == _digest(canonical),
                 "product descriptor or lock mismatch")
        verify_snapshot(archive, raw, canonical, rows, receipt if reference is None else reference,
                read_notice=read_notice)
    except (KeyError, BadZipFile) as error:
        raise ValueError(f"invalid product archive: {error}") from error
    return path


def _selected_images(command, path, root, store, rows, configs, stack):
    from xplat_engine.build.artifacts import output_lock
    from xplat_engine.verification.images import tested_image
    operation = "configure" if command == "package" else command
    attempts = {row["id"]: _run(row, path, root, store / row["id"], operation) for row in rows}
    for row, config in zip(rows, configs):
        key = row["id"]
        out = store / key
        stack.enter_context(output_lock(out))
        if command in {"test", "package"}:
            owner = _manifest_path(row["project"], path, root)
            image, report, attempt = tested_image(out, owner)
            _require(command != "test" or attempt == attempts[key],
                     f"{key}: member test was superseded during the product test")
        else:
            image, report, attempt = (out / "current").resolve(), None, None
        _require(_configuration(row, image) == config, f"{key}: built unexpected image")
        yield key, image, report, attempt


def action(command, product_path, platform_root, out_dir=None, locked=False, archive=None, expected_sha256=None):
    """Configure component projects, build their locked images and publish a complete product."""
    from xplat_engine.infrastructure.files import inventory

    path, root = Path(product_path).resolve(), Path(platform_root).resolve()
    def read_notice(name):
        return (root / "licenses" / name).read_bytes()

    _require(command in {"configure", "build", "test", "package", "verify"}, f"unsupported product action {command}")
    if command == "verify" and expected_sha256 is not None:
        _require(archive is not None, "detached verification needs --archive")
        product, rows = load_product(path, root, verify_only=True)
        return _verify_archive(Path(archive), expected_sha256, canonical_json(product), rows, read_notice)
    product_id = None
    if out_dir is None:
        try:
            product_id = declared_product_id(path)
        except (OSError, ValueError):
            if command == "test":
                revoke_test_outputs(path, None, PRODUCT_PROOF, PRODUCT_LOCK_FILE)
            raise
    out = Path(out_dir or path.parent / "build" / product_id).resolve()
    out.mkdir(parents=True, exist_ok=True)
    lock_file, receipt_file = out / "product.lock", out / "product-build.json"
    proof = out / PRODUCT_PROOF
    with file_lock(out / PRODUCT_LOCK_FILE), ExitStack() as images_locked:
        attempt = begin_test(proof, path) if command == "test" else None
        spec = path.read_bytes()
        product, rows = load_product(path, root, spec, verify_only=command == "verify")
        _require(product_id is None or product["id"] == product_id, "product changed before the operation")
        canonical = canonical_json(product)
        name = product["id"] + "-" + product["version"]
        if command == "verify":
            store = out / "packages"
            generation = (store / name).resolve()
            published = generation / "receipt.json"
            _require(generation.parent == (store / "generations").resolve() and published.is_file(),
                     "missing published product receipt")
            archive_path = Path(archive or out / (name + ".zip"))
            return _verify_archive(archive_path, generation.name, canonical, rows, read_notice, published.read_bytes())
        notices = {name: _manifest_path(ref, path, root).read_bytes() for name, ref in product.get("notices", {}).items()}
        _require(all(data.strip() for data in notices.values()), "empty product notice")
        notice_hashes = {name: _digest(data) for name, data in notices.items()}
        if not locked:
            previous = lock_file.read_bytes() if lock_file.is_file() else None
            _configure(path, root, out, _digest(spec), product, rows, notice_hashes)
        _require(lock_file.is_file(), "product lock missing; configure the product first")
        raw = lock_file.read_bytes()
        if not locked and command != "test" and previous != raw:
            invalidate_test(proof)
        config = json.loads(raw)
        _require(config.get("format") in LOCK_FORMATS and config.get("product_sha256") == _digest(spec),
                 "product lock mismatch: configure the changed product")
        _require(config.get("notices", {}) == notice_hashes, "product notice changed: configure the product again")
        store = out / "configurations" / _digest(raw)
        _require(config["images"] == [_configuration(row, store / row["id"]) for row in rows], "image lock mismatch")
        if command == "configure":
            if locked:
                for row in rows:
                    _run(row, path, root, store / row["id"], "configure")
                _lock_members(images_locked, rows, store)
                _verify_inputs(path, root, store, product, rows, config)
            return lock_file
        qualification = read_test_proof(proof, path) if command == "package" else None
        images, observations, snapshots, members = {}, {}, {}, {}
        for key, image, report, member_attempt in _selected_images(
                command, path, root, store, rows, config["images"], images_locked):
            snapshots[key] = image
            images[key] = files = inventory(image)
            if report is not None:
                observations[key] = {"level": report["level"], "report": report, "inputs": _image_identity(files)}
                members[key] = member_attempt
        record = {"format": PRODUCT_RECEIPT, "lock_sha256": _digest(raw),
                  "images": images, "verification": observations}
        receipt = canonical_json(record)
        if command == "package":
            _require(qualification.get("receipt") == record and qualification.get("members") == members,
                     "tested generations or attempts differ; run a complete product test")
            with tempfile.TemporaryDirectory(dir=out) as temp:
                draft = Path(temp) / "product.zip"
                with ZipFile(draft, "w") as bundle:
                    _zip_file(bundle, "inventory.json", receipt)
                    _zip_file(bundle, "product.json", canonical)
                    _zip_file(bundle, "product.lock", raw)
                    for notice, data in sorted(notices.items()):
                        _zip_file(bundle, "notices/" + notice, data)
                    for key, files in sorted(images.items()):
                        plan = json.loads((snapshots[key] / "build-ir.json").read_bytes())
                        for entry, data in linked_notices(key, plan, lambda name: (snapshots[key] / name).read_bytes()):
                            _zip_file(bundle, entry, canonical_json(data))
                        for filename in sorted(files):
                            _zip_file(bundle, f"images/{key}/{filename}", (snapshots[key] / filename).read_bytes())
                verify_snapshot(draft, raw, canonical, rows, receipt, read_notice=read_notice, issuing=True)
                _verify_inputs(path, root, store, product, rows, config)
                _atomic(receipt_file, receipt)
                return _publish_package(out, name, draft, receipt)
        _verify_inputs(path, root, store, product, rows, config)
        _atomic(receipt_file, receipt)
        if command == "test":
            complete_test(proof, attempt, {"receipt": record, "members": members})
        return receipt_file
