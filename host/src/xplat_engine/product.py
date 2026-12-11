"""Compose named board images into one reproducible product package."""
import argparse
from contextlib import ExitStack
from graphlib import CycleError, TopologicalSorter
from io import BytesIO
import json
import os
from pathlib import Path
import re
import tempfile
from zipfile import BadZipFile, ZIP_STORED, ZipFile, ZipInfo

from .common import (begin_test, complete_test, file_lock, invalidate_test, publish as _atomic,
                     read_test_proof, require as _require, revoke_test_outputs, sha as _digest)
from .manifest import _parse_document
from .executors import validate_report
from .notices import validate_image_notices

PRODUCT_LOCK = "xplat-product-lock-v2"
LOCK_FORMATS = {"xplat-product-lock-v1", PRODUCT_LOCK}

PRODUCT_RECEIPT = "xplat-product-build-v2"
PRODUCT_PROOF = ".xplat-product-test.json"
PRODUCT_LOCK_FILE = ".xplat-product.lock"
IDENTIFIER = re.compile(r"[a-z][a-z0-9._-]{0,63}")


def _encoded(value):
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n").encode()


def _manifest_path(ref, path, root, *, must_exist=True):
    _require(isinstance(ref, str) and ref and not ref.startswith("/") and "\\" not in ref and ":" not in ref,
             f"invalid product project reference {ref!r}")
    base = root if ref.startswith("@xplat/") else path.parent
    result = (base / ref.removeprefix("@xplat/")).resolve()
    _require(result.is_relative_to(base.resolve()), f"project escapes root: {ref}")
    _require(not must_exist or result.is_file(), f"missing project {ref}")
    return result


def load_product(path, root, raw=None, *, verify_only=False):
    """Return the product and images in a deterministic dependency order."""
    product = _parse_document(raw if raw is not None else path.read_bytes(), path.suffix.lower(), path)
    _require(isinstance(product, dict) and set(product) - {"notices"} == {"schema", "kind", "id", "version", "images"}
             and type(product["schema"]) is int and product["schema"] == 1
             and product["kind"] == "product", "expected a product schema 1 document")
    _require(isinstance(product["id"], str) and IDENTIFIER.fullmatch(product["id"]), "invalid product id")
    _require(isinstance(product["version"], str) and re.fullmatch(r"(?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*)){2}", product["version"]),
             "invalid product version")
    _require(isinstance(product["images"], list) and product["images"], "expected product images")
    notices = product.get("notices", {})
    _require(isinstance(notices, dict), "expected a mapping of product notices")
    for name, ref in notices.items():
        _require(isinstance(name, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", name),
                 f"invalid product notice name: {name!r}")
        _manifest_path(ref, path, root, must_exist=not verify_only)
    by_id, graph, board_revisions, identities = {}, {}, {}, set()
    fields = {"id", "node", "image", "target", "profile", "board", "revision", "project", "depends_on"}
    for row in product["images"]:
        _require(isinstance(row, dict) and set(row) == fields, "invalid product image fields")
        for key in sorted(fields - {"project", "depends_on"}):
            _require(isinstance(row[key], str) and IDENTIFIER.fullmatch(row[key]), f"invalid image {key}")
        key, node = row["id"], row["node"]
        pair = (node, row["image"])
        _require(key not in by_id and pair not in identities, f"duplicate image identity {key}, {pair}")
        identities.add(pair)
        identity = (row["board"], row["revision"])
        _require(board_revisions.setdefault(node, identity) == identity, f"conflicting board identity for {node}")
        _manifest_path(row["project"], path, root, must_exist=not verify_only)
        deps = row["depends_on"]
        _require(isinstance(deps, list) and all(isinstance(d, str) for d in deps) and len(deps) == len(set(deps)),
                 f"{key}: invalid image dependencies")
        graph[key] = sorted(deps)
        by_id[key] = row
    for key, deps in graph.items():
        _require(set(deps) <= by_id.keys(), f"{key}: unknown image dependency")
    try:
        order = TopologicalSorter(dict(sorted(graph.items()))).static_order()
        return product, [by_id[key] for key in order]
    except CycleError as error:
        raise ValueError(f"product image cycle: {' -> '.join(error.args[1])}") from error


def _run(row, project_file, root, image_dir, command, *, locked=True):
    from .build import run
    args = argparse.Namespace(command=command, target=row["target"], profile=row["profile"],
                              out_dir=image_dir, locked=locked)
    return run(args, _manifest_path(row["project"], project_file, root), root)


def _identity(ir, row):
    for field in ("board", "revision", "target", "profile", "image"):
        _require(ir.get(field) == row[field], f"{row['id']}: {field} needs {row[field]!r}, IR has {ir.get(field)!r}")


def _configuration(row, directory):
    ir = (directory / "build-ir.json").read_bytes()
    _identity(json.loads(ir), row)
    return {"id": row["id"], "ir_sha256": _digest(ir), "lock_sha256": _digest((directory / "platform.lock").read_bytes())}


def _configure(path, root, out, product_hash, canonical, rows, notices):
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
                "descriptor_sha256": _digest(canonical), "images": images}
        if notices:
            lock["notices"] = notices
        raw = _encoded(lock)
        dest = store / _digest(raw)
        if dest.exists():
            _require(images == [_configuration(row, dest / row["id"]) for row in rows], "damaged product configuration")
        else:
            stage.rename(dest)
        _atomic(out / "product.lock", raw)


def _image_identity(files):
    return _digest(_encoded({name: value for name, value in files.items()
                             if name not in {"manifest.json", "test-result.json"}}))


def _zip_file(archive, name, data):
    info = ZipInfo(name, (1980, 1, 1, 0, 0, 0))
    info.create_system = 3
    info.external_attr = 0o100644 << 16
    archive.writestr(info, data, compress_type=ZIP_STORED)


def _verify(archive_path, raw_lock, canonical_product, rows, reference, *, read_notice=None, issuing=False):
    """Check the closed member set against the local build receipt and frozen IR."""
    receipt = json.loads(reference)
    _require(receipt.get("format") in {"xplat-product-build-v1", PRODUCT_RECEIPT},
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
                if not issuing:
                    validate_report(observation.get("report"), require_status=current, historical=True)
                _require(observation["inputs"] == _image_identity(files) and
                         observation["level"] == observation["report"]["level"], f"{key}: invalid test image binding")
                _require(files.get("build-ir.json") == config["ir_sha256"] and
                         files.get("platform.lock") == config["lock_sha256"], f"{key}: image lock differs")
                plan = json.loads(archive.read(f"images/{key}/build-ir.json"))
                _identity(plan, row)
                if issuing:
                    validate_report(observation.get("report"), require_status=True, plan=plan)
                image_lock = json.loads(archive.read(f"images/{key}/platform.lock"))
                _require(image_lock.get("plan_sha256") == config["ir_sha256"], f"{key}: lock is not bound to this IR")
                if issuing or lock["format"] == PRODUCT_LOCK:
                    _require(read_notice is not None, "missing reviewed product notice source")
                    link_map = archive.read(f"images/{key}/link.map").decode() if "link.map" in files else ""
                    validate_image_notices(read_notice, key, plan, image_lock, link_map, notices)
                for name, sha in files.items():
                    _require(name == Path(name).name and name not in {".", ".."}, f"unexpected file name: {name}")
                    entry = "images/" + key + "/" + name
                    expected.add(entry)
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
        _verify(archive, raw, canonical, rows, receipt if reference is None else reference,
                read_notice=read_notice)
    except (KeyError, BadZipFile) as error:
        raise ValueError(f"invalid product archive: {error}") from error
    return path


def _selected_images(command, path, root, store, rows, configs, stack):
    from .build import output_lock, tested_image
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
    from .build import inventory

    path, root = Path(product_path).resolve(), Path(platform_root).resolve()
    def read_notice(name):
        return (root / "licenses" / name).read_bytes()

    _require(command in {"configure", "build", "test", "package", "verify"}, f"unsupported product action {command}")
    if command == "verify" and expected_sha256 is not None:
        _require(archive is not None, "detached verification needs --archive")
        product, rows = load_product(path, root, verify_only=True)
        return _verify_archive(Path(archive), expected_sha256, _encoded(product), rows, read_notice)
    product_id = None
    if out_dir is None:
        try:
            descriptor = _parse_document(path.read_bytes(), path.suffix.lower(), path)
            product_id = descriptor.get("id") if isinstance(descriptor, dict) else None
            _require(isinstance(product_id, str) and IDENTIFIER.fullmatch(product_id), "invalid product id")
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
        canonical = _encoded(product)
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
            _configure(path, root, out, _digest(spec), canonical, rows, notice_hashes)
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
        receipt = _encoded(record)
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
                        for filename in sorted(files):
                            _zip_file(bundle, f"images/{key}/{filename}", (snapshots[key] / filename).read_bytes())
                _verify(draft, raw, canonical, rows, receipt, read_notice=read_notice, issuing=True)
                _atomic(receipt_file, receipt)
                return _publish_package(out, name, draft, receipt)
        _atomic(receipt_file, receipt)
        if command == "test":
            complete_test(proof, attempt, {"receipt": record, "members": members})
        return receipt_file
