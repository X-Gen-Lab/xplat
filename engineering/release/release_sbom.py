#!/usr/bin/env python3
"""Build a deterministic SPDX 2.3 inventory from the candidate archives, locked source and execution receipts."""
import argparse
import base64
import configparser
import csv
from datetime import datetime, timezone
from email.parser import BytesParser
import hashlib
import io
import json
from pathlib import Path, PurePosixPath
import re
import stat
import subprocess
import sys
import tarfile
import tempfile
from urllib.parse import quote
from zipfile import BadZipFile, ZipFile

ROOT = Path(__file__).resolve().parents[2]
if not __package__:
    checkout = Path(__file__).resolve().parents[2]
    sys.path[:0] = [str(checkout), str(checkout / "host/src")]

from engineering.release.rc_inventory import KERNEL, KERNEL_COMMIT, KERNEL_HASH, REPO_URL, UNKNOWN, expected, identifier, json_data, package, relative, require
from xplat_engine.model.archive_inputs import read_members
from xplat_engine.model.build import IR_FORMAT, LOCK_FORMAT
from xplat_engine.verification.notices import gnu_linked_files, sdcc_linked_objects
from xplat_engine.product import canonical_json, load_product, verify_snapshot

from engineering.release.release_layout import (PACKAGING_LOCK, Source, packaging_versions, platform_sources,
                                                sdk_sources, summaries, target_evidence, unpack_sdk)
from engineering.release.release_matrix import NATIVE, RECORDS, RISCV, TARGETS, encoded, validate_native_records, validate_tested_inventory
from host.packaging.xplat_dist import BUILD_FILES, WHEEL_METADATA_INPUTS, wheel_path


from engineering.release.release_coverage import C_SOURCES, MIN_PERCENT, PYTHON_MODULES, REPORT_FORMAT


COVERAGE = {**dict.fromkeys(PYTHON_MODULES, "branches"), **dict.fromkeys(C_SOURCES, "lines")}
BUILD_INPUTS = set(BUILD_FILES)
NATIVE_SDKS = {
    "esp32s3-idf": ("ESP-IDF", "https://github.com/espressif/esp-idf.git"),
    "zephyr-native": ("Zephyr", "https://github.com/zephyrproject-rtos/zephyr.git"),
}


def sha(data):
    return hashlib.sha256(data).hexdigest()


def read_zip(data):
    with ZipFile(io.BytesIO(data)) as archive:
        members = {}
        for item in archive.infolist():
            name = relative(item.filename)
            require(name == item.orig_filename and name not in members and not item.is_dir() and
                    stat.S_IFMT(item.external_attr >> 16) in (0, stat.S_IFREG), "unexpected ZIP member: " + name)
            members[name] = archive.read(item)
        return members


class Inventory:
    def __init__(self):
        self.packages = {}
        self.files = {}
        self.relations = set()
        self.extracted = {}

    def pkg(self, kind, key, name, version, *, location=UNKNOWN, declared=UNKNOWN, details="", digest=None,
            external_refs=()):
        sid = identifier(kind, key)
        record = package(sid, name, version, location, declared, details)
        if digest is not None:
            require(isinstance(digest, str) and re.fullmatch("[0-9a-f]{64}", digest), "invalid SHA-256 for " + name)
            record["checksums"] = [{"algorithm": "SHA256", "checksumValue": digest}]
        if external_refs:
            record["externalRefs"] = list(external_refs)
        require(self.packages.setdefault(sid, record) == record, "inconsistent package " + name)
        return sid

    def file(self, name, data, holder):
        sid = identifier("File", relative(name))
        record = {"SPDXID": sid, "fileName": "./" + name, "checksums": [
            {"algorithm": "SHA1", "checksumValue": hashlib.sha1(data).hexdigest()},
            {"algorithm": "SHA256", "checksumValue": sha(data)}], "licenseConcluded": UNKNOWN,
            "licenseInfoInFiles": [UNKNOWN], "copyrightText": UNKNOWN}
        require(self.files.setdefault(sid, record) == record, "inconsistent file " + name)
        self.relations.add((holder, "CONTAINS", sid))
        return sid

    def document(self, src):
        contained = {}
        for holder, relationship, member in self.relations:
            if relationship == "CONTAINS" and member in self.files:
                contained.setdefault(holder, []).append(self.files[member]["checksums"][0]["checksumValue"])
        for holder, sums in contained.items():
            self.packages[holder].update(filesAnalyzed=True, licenseInfoFromFiles=[UNKNOWN],
                packageVerificationCode={"packageVerificationCodeValue":
                                         hashlib.sha1("".join(sorted(sums)).encode()).hexdigest()})
        result = {"spdxVersion": "SPDX-2.3", "dataLicense": "CC0-1.0", "SPDXID": "SPDXRef-DOCUMENT",
                  "name": f"XPlat v{src.layout.version} software release", "creationInfo": {
                      "creators": ["Tool: XPlat release inventory"], "created": datetime.fromtimestamp(
                          src.epoch, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")},
                  "packages": [self.packages[k] for k in sorted(self.packages)],
                  "files": [self.files[k] for k in sorted(self.files)],
                  "relationships": [{"spdxElementId": a, "relationshipType": b, "relatedSpdxElement": c}
                                    for a, b, c in sorted(self.relations)],
                  "hasExtractedLicensingInfos": list(self.extracted.values())}
        result["documentNamespace"] = REPO_URL + "/spdx/" + sha(canonical_json(result))
        return (json.dumps(result, sort_keys=True, indent=2, ensure_ascii=False) + "\n").encode()

    def notices(self, target, *names):
        for name in names:
            fid = identifier("File", "verification/licenses/" + name)
            require(fid in self.files, "missing delivered license notice: " + name)
            self.relations.add((fid, "DOCUMENTATION_OF", target))
            shipped = identifier("File", "notices/" + name)
            if shipped in self.files:
                self.relations.add((shipped, "DOCUMENTATION_OF", target))


def check_distributions(src, wheel, sdist):
    selected = src.blob("host/packaging/files.txt").decode().splitlines()
    require(selected and selected == sorted(set(selected)), "invalid reviewed distribution inventory")
    paths = set(selected) | set(WHEEL_METADATA_INPUTS)
    bound = {wheel_path(path): path for path in paths}
    dist = src.layout.dist
    info = dist + ".dist-info/"
    metadata = {info + name for name in ("METADATA", "RECORD", "WHEEL", "top_level.txt", "entry_points.txt")}
    require(set(wheel) == set(bound) | metadata, "wheel disagrees with reviewed distribution inventory")
    for path, original in bound.items():
        require(wheel[path] == src.blob(original), "wheel source drift: " + original)
    rows = list(csv.reader(io.StringIO(wheel[info + "RECORD"].decode())))
    require(all(len(row) == 3 for row in rows) and sorted(row[0] for row in rows) == sorted(wheel),
            "invalid wheel RECORD member set")
    for name, digest, size in rows:
        if name == info + "RECORD":
            require(not digest and not size, "invalid RECORD self-entry")
        else:
            actual = base64.urlsafe_b64encode(hashlib.sha256(wheel[name]).digest()).rstrip(b"=").decode()
            require(digest == "sha256=" + actual and size == str(len(wheel[name])), "wheel RECORD drift: " + name)
    require(wheel[info+"entry_points.txt"].decode().splitlines() == ["[console_scripts]", "xplat = xplat_engine.cli:main"],
            "unexpected console entry points")
    require(wheel[info+"top_level.txt"].decode().splitlines() == ["xplat_engine"], "unexpected wheel package")
    require(b"Tag: py3-none-any" in wheel[info+"WHEEL"].splitlines(), "incorrect wheel tag")
    with tarfile.open(fileobj=io.BytesIO(sdist), mode="r:gz") as archive:
        files, seen = {}, set()
        for entry in archive:
            path = relative(entry.name)
            require(path not in seen and (path == dist or path.startswith(dist + "/")) and
                    (entry.isdir() or entry.isfile()), "unexpected sdist member: " + path)
            seen.add(path)
            if entry.isfile():
                files[path[len(dist)+1:]] = archive.extractfile(entry).read()
    require(set(files) == set(selected) | BUILD_INPUTS | {"PKG-INFO", "setup.cfg"}, "sdist member set differs")
    for name in set(selected) | BUILD_INPUTS:
        require(files[name] == src.blob(name), "sdist source drift: " + name)
    config = configparser.ConfigParser()
    config.read_string(files["setup.cfg"].decode())
    require(config.sections() == ["egg_info"] and not config.defaults() and
            dict(config["egg_info"]) == {"tag_build": "", "tag_date": "0"}, "unexpected generated sdist build options")
    for raw in (files["PKG-INFO"], wheel[info + "METADATA"]):
        meta = BytesParser().parsebytes(raw)
        require(meta["Name"] == "xplat-engine" and meta["Version"] == src.layout.version, "incorrect distribution metadata")
    require(files["PKG-INFO"] == wheel[info + "METADATA"], "wheel/sdist metadata drift")
    return files


def native_dependencies(inv, proof, target, revision, records, lock):
    tools = lock["tools"]
    packages = tools["python_distributions"]
    require(isinstance(packages, list) and packages and all(isinstance(p, dict)
            and set(p) == {"distribution", "version", "sha256"} for p in packages),
            f"{target}: invalid installed Python package inventory")
    environment = [(p["distribution"], p["version"]) for p in packages]
    require(sha(encoded(environment)) == tools["python_packages_sha256"],
            f"{target}: installed Python package inventory differs from lock")
    target_id = inv.pkg("NativeVerification", target, f"{target} execution records", revision)
    inv.relations.add((proof, "CONTAINS", target_id))
    for name, raw in records.items():
        inv.file(f"verification/matrix/{target}/{name}", raw, target_id)

    name, url = NATIVE_SDKS[target]
    sdk = tools["sdk"]
    commit = sdk["commit"]
    require(isinstance(commit, str) and re.fullmatch(r"[0-9a-f]{40}", commit),
            f"{target}: invalid native SDK identity")
    sdk_id = inv.pkg("NativeSDK", url + "@" + commit, name, commit,
                     location=f"git+{url}@{commit}",
                     details="Native SDK source locked for model verification. See its platform.lock for Git links.")
    inv.relations.add((sdk_id, "BUILD_DEPENDENCY_OF", target_id))

    seen = set()
    for package in packages:
        name, version, digest = package["distribution"], package["version"], package["sha256"]
        require(isinstance(name, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", name)
                and isinstance(version, str) and version.strip() and isinstance(digest, str),
                f"{target}: invalid installed Python package identity")
        normalized = re.sub(r"[-_.]+", "-", name).lower()
        require(normalized not in seen, f"{target}: duplicate installed Python package: {name}")
        seen.add(normalized)
        purl = f"pkg:pypi/{normalized}@{quote(version, safe='')}"
        ref = {"referenceCategory": "PACKAGE-MANAGER", "referenceType": "purl", "referenceLocator": purl}
        sid = inv.pkg("NativePython", purl + ":" + digest, normalized, version, digest=digest,
                      details="Installed Python distribution fingerprint from a native build lock.", external_refs=(ref,))
        inv.relations.add((sid, "BUILD_DEPENDENCY_OF", target_id))


def check_proof(src, members, inv, proof):
    revision = json_data(members["revision.json"])
    require(revision["revision"] == src.commit and revision["version"] == src.layout.version and revision["physical_runs"] == 0,
            "verification ZIP belongs to another release")
    tracked = set(src.git("ls-tree", "-r", "--name-only", src.commit, "licenses").decode().splitlines())
    matrix = json_data(members["matrix/inventory.json"])
    require(matrix["format"] == "xplat-software-matrix-v1" and matrix["physical_runs"] == 0
            and set(matrix["targets"]) == {r[0] for r in (*TARGETS, RISCV)} | NATIVE.keys(), "incomplete software verification matrix")
    rows = matrix["targets"]
    targets = {row[0]: (row[2], row[4]) for row in (*TARGETS, RISCV)}
    legacy = src.layout.version == "0.4.0"
    expected_set = tracked | {"revision.json", "core-coverage.json", "matrix/inventory.json",
                              "sdk-consumer.json", "platform-consumer.json", "product-consumer.json",
                              "distribution-toolchain.json"}
    for target, row in rows.items():
        prefix = f"matrix/{target}/"
        for filename in RECORDS:
            key = prefix + filename
            expected_set.add(key)
            expected(members[key], row["artifact_sha256"][filename], key)
        plan = json_data(members[prefix + "build-ir.json"])
        lock = json_data(members[prefix + "platform.lock"])
        level = "host" if target == "host" else "model"
        require(plan["target"] == target and plan["board"] == row["board"] and plan["revision"] == row["revision"]
                and lock["plan_sha256"] == sha(members[prefix + "build-ir.json"]) and row["execution"] == level
                and json_data(members[prefix + "test-result.json"])["level"] == level, "matrix identity drift: " + target)
        require(lock["inputs"] == plan["inputs"], "execution inputs disagree with lock: " + target)
        if target in NATIVE:
            example = NATIVE[target][0]
            records = {name: members[prefix + name] for name in RECORDS}
            # The reviewed Git tree identifies the historical format, independently of receipt fields.
            validate_native_records(target, row, records, src.commit, src.blob, legacy=legacy)
            if not legacy:
                native_dependencies(inv, proof, target, src.commit, records, lock)
        else:
            example, firmware = targets[target]
            if not legacy:
                validate_tested_inventory(target, row["artifact_sha256"], firmware)
        for key, digest in lock["engine"].items():
            expected(src.blob(key), digest, "matrix engine " + key)
        for key, digest in plan["inputs"].items():
            scope, name = relative(key).split("/", 1)
            require(scope in {"platform", "project"}, "unknown matrix input scope")
            source = "examples/" + example + "/" + name if scope == "project" else name
            expected(src.blob(source), digest, target + " " + source)
    require(set(members) == expected_set, "unexpected verification archive member set")
    for name in tracked:
        require(members[name] == src.blob(name), "verification source drift: " + name)
    gate = json_data(members["core-coverage.json"])
    require(gate["format"] == REPORT_FORMAT and gate["passed"] is True and
            gate["minimum_per_file"] == MIN_PERCENT and len(gate["files"]) == len(COVERAGE)
            and {row["source"]: row["metric"] for row in gate["files"]} == COVERAGE, "coverage gate is incomplete")
    for row in gate["files"]:
        expected(src.blob(row["source"]), row["sha256"], row["source"])
        require(row["passed"] is True and row["total"] > 0 and row["total"] >= row["covered"]
                and row["covered"] * 100 >= row["total"] * MIN_PERCENT, "failed coverage gate: " + row["source"])
    for name, data in members.items():
        inv.file("verification/" + name, data, proof)
    return rows


def shipped_archives(src, inv, assets):
    expected(src.blob(KERNEL), KERNEL_HASH, KERNEL)
    kernel = inv.pkg("Upstream", KERNEL, "FreeRTOS-Kernel source archive", "V11.1.0",
                     location="git+https://github.com/FreeRTOS/FreeRTOS-Kernel.git@" + KERNEL_COMMIT,
                     declared="MIT", digest=KERNEL_HASH, details="Upstream project declaration is MIT. The full archive "
                     "also contains file-specific BSD-3-Clause, MIT AND BSD-3-Clause and Apache-2.0 terms. "
                     "See individual file headers.")
    inv.notices(kernel, "FreeRTOS-Kernel.txt")
    for name in (src.layout.wheel, src.layout.sdist, src.layout.platform):
        inv.relations.add((assets[name], "CONTAINS", kernel))
    return kernel


def linked_inputs(src, inv, sid, lock, link_map):
    tools = lock["tools"]
    if "gcc" in tools:
        compiler = tools["gcc"]["version"]
        for name, record in tools.items():
            if isinstance(record, dict) and "sha256" in record:
                tool = inv.pkg("Tool", name + record["sha256"], name, record.get("version", UNKNOWN),
                               digest=record["sha256"])
                inv.relations.add((tool, "BUILD_TOOL_OF", sid))
        selected = gnu_linked_files(tools, link_map)
        avr = None
        if tools["compiler_target"] == "avr":
            avr = inv.pkg("Upstream", "avr-libc", "avr-libc", UNKNOWN, location="https://github.com/avrdudes/avr-libc",
                          details="AVR startup and library inputs have individually locked checksums. The build lock "
                          "does not identify the distribution version. Per-file terms are in licenses/avr-libc.txt.")
            inv.notices(avr, "avr-libc.txt")
            inv.relations.add((sid, "DEPENDS_ON", avr))
        for path, digest in tools["runtime_files"].items():
            name = PurePosixPath(path).name
            linked = name in selected
            license_name = UNKNOWN
            notes = "Locked GNU toolchain input."
            if name == "libgcc.a":
                license_name = "GPL-3.0-or-later WITH GCC-exception-3.1"
                notes += " See licenses/GPL-3.txt and licenses/GCC-runtime-exception.txt."
            elif tools["compiler_target"] == "avr" and (name.endswith((".a", ".o"))):
                notes += " Supplied by avr-libc; see per-file terms in licenses/avr-libc.txt."
            runtime = inv.pkg("Runtime", path + digest, path, compiler if name == "libgcc.a" else UNKNOWN,
                              declared=license_name, details=notes, digest=digest)
            if name == "libgcc.a":
                inv.notices(runtime, "GPL-3.txt", "GCC-runtime-exception.txt")
            elif avr and name.endswith((".a", ".o")):
                inv.relations.add((avr, "CONTAINS", runtime))
            inv.relations.add((sid, "STATIC_LINK", runtime) if linked else (runtime, "BUILD_DEPENDENCY_OF", sid))
        return
    for name, digest in tools["helpers"].items():
        tool = inv.pkg("Tool", name + digest, name, tools["version"] if name == "sdcc" else UNKNOWN, digest=digest)
        inv.relations.add((tool, "BUILD_TOOL_OF", sid))
    notice = json_data(src.blob("licenses/SDCC-MCS51-runtime.json"))
    for name, digest in notice["license_texts"].items():
        expected(src.blob("licenses/" + relative(name)), digest, name)
    linked = sdcc_linked_objects(link_map)
    matches = [v for v in notice["versions"] if {k: o["library"] for k, o in v["objects"].items()} == linked
               and all(tools["libraries"].get(k) == h for k, h in v["libraries"].items())]
    require(len(matches) == 1, "linked SDCC runtime objects do not match the reviewed license record")
    record = matches[0]
    license_id = notice["license"]
    inv.extracted[license_id] = {"licenseId": license_id, "name": "SDCC MCS-51 runtime linking exception",
                                 "extractedText": src.blob("licenses/SDCC-MCS51-runtime.txt").decode()}
    subset = inv.pkg("Runtime", record["package_sha256"], "SDCC MCS-51 linked runtime objects", record["version"],
                     declared=license_id, location=record["package_url"],
                     details="Source package SHA-256 " + record["package_sha256"] + "; linked objects and source digests: " +
                     json.dumps(record["objects"], sort_keys=True))
    inv.relations.add((sid, "STATIC_LINK", subset))
    inv.notices(subset, "GPL-2.txt", "SDCC-MCS51-runtime.txt", "SDCC-MCS51-runtime.json")
    for name, digest in tools["libraries"].items():
        lib = inv.pkg("Runtime", name + digest, name, tools["version"], digest=digest,
                      details="SDCC small-model archive supplied to the linker.")
        inv.relations.add((lib, "BUILD_DEPENDENCY_OF", sid))


def robot(src, inv, product, archive, members, matrix, origin, kernel):
    template = src.blob("products/robot-lab/product.json")
    manifest, rows = load_product(ROOT / "products/robot-lab/product.json", ROOT, template, verify_only=True)
    canonical = canonical_json(manifest)
    require(len(rows) == 4 and {r["id"] for r in rows} == {"remote-app", "controller-app", "sensor-check", "io-app"},
            "expected four robot images")
    raw_lock = members["product.lock"]
    require(json_data(raw_lock)["descriptor_sha256"] == sha(canonical), "product descriptor drift")
    verify_snapshot(io.BytesIO(archive), raw_lock, canonical, rows, members["inventory.json"],
            read_notice=lambda name: src.blob("licenses/" + name))
    product_notices = "notices" in json_data(src.blob("platform/schemas/product.schema.json"))["properties"]
    if product_notices:
        required = {"FreeRTOS-Kernel.txt", "FreeRTOS-Kernel-attribution.txt", "avr-libc.txt",
                    "SDCC-MCS51-runtime.json", "SDCC-MCS51-runtime.txt", "GPL-2.txt",
                    "GPL-3.txt", "GCC-runtime-exception.txt"}
        require(required <= manifest.get("notices", {}).keys(), "missing four-board redistribution notices")
        for name in required:
            require(members["notices/" + name] == src.blob("licenses/" + name),
                    "incorrect four-board redistribution notice: " + name)
    for path, raw in members.items():
        inv.file(path, raw, product)
    for row in rows:
        image = row["id"]
        ref = row["project"]
        require(ref.startswith("@xplat/"), "expected repository-owned robot project")
        base = PurePosixPath(relative(ref[7:])).parent
        prefix = f"images/{image}/"
        ir = json_data(members[prefix + "build-ir.json"])
        lock = json_data(members[prefix + "platform.lock"])
        require(ir["format"] == IR_FORMAT and lock["format"] == LOCK_FORMAT
                and lock["inputs"] == ir["inputs"], "source locks disagree: " + image)
        sid = inv.pkg("Image", image, image, manifest["version"], details=f"{ir['board']}@{ir['revision']}; {ir['target']}/{ir['profile']}")
        inv.relations.add((product, "CONTAINS", sid))
        inv.relations.add((sid, "GENERATED_FROM", origin))
        payloads = {p for p in members if p.startswith(prefix)}
        for path in sorted(payloads):
            inv.file(path, members[path], sid)
        firmware, = [k for k in payloads if PurePosixPath(k).suffix in {".bin", ".ihx", ".hex"}]
        expected(members[firmware], matrix[ir["target"]]["artifact_sha256"][PurePosixPath(firmware).name],
                 "independent matrix firmware " + firmware)
        def source(key):
            kind, name = relative(key).split("/", 1)
            require(kind in ("project", "platform"), "unknown source scope: " + key)
            return str(base / name) if kind == "project" else name
        for key, digest in ir["inputs"].items():
            expected(src.blob(source(key)), digest, "IR source " + key)
        for key, digest in lock["engine"].items():
            expected(src.blob(key), digest, "locked engine " + key)
        for record in lock["plugins"].values():
            expected(src.blob("host/src/" + record["module"].replace(".", "/") + ".py"), record["sha256"], "locked plugin")
        require(set(ir["modules"]) == set(ir["packages"]), "selected module inventory mismatch")
        for name, data in ir["packages"].items():
            path = source(data["manifest"])
            meta = json_data(src.blob(path))
            require(meta["id"] == name and meta["version"] == data["version"] and meta["kind"] == data["kind"]
                    and set(data["sources"]) <= set(ir["sources"]) and set(data["headers"]) <= set(ir["headers"]),
                    "unbound selected module: " + name)
            component = inv.pkg("Component", path, name, data["version"], location=src.location,
                                details=path + " SHA-256 " + ir["inputs"][data["manifest"]])
            inv.relations.add((sid, "DEPENDS_ON", component))
        for entry in ir["archives"]:
            require(source(entry["file"]) == KERNEL and entry["sha256"] == KERNEL_HASH
                    and entry["prefix"].endswith(KERNEL_COMMIT), "unknown compiled source archive")
            raw = src.blob(KERNEL)
            extracted = read_members(raw, entry["prefix"], list(entry["members"]))
            for path, digest in entry["members"].items():
                expected(extracted[path], digest, path)
            prefix_key = "archive/" + entry["id"] + "/"
            compiled = sorted(k.removeprefix(prefix_key) for k in ir["sources"] if k.startswith(prefix_key))
            require(compiled and all(b"SPDX-License-Identifier: MIT" in extracted[k][:3000] for k in compiled),
                    "unreviewed FreeRTOS translation unit licensing")
            used = inv.pkg("Runtime", KERNEL + "/" + image, "FreeRTOS-Kernel selected translation units", "V11.1.0",
                           declared="MIT", details=json.dumps({k: entry["members"][k] for k in compiled}, sort_keys=True))
            inv.relations.update({(sid, "STATIC_LINK", used), (used, "GENERATED_FROM", kernel)})
            inv.notices(used, "FreeRTOS-Kernel.txt")
            if product_notices:
                inv.notices(used, "FreeRTOS-Kernel-attribution.txt")
        linked_inputs(src, inv, sid, lock, members[prefix + "link.map"].decode())


def generate(revision, assets, destination):
    src = Source(revision)
    names = src.layout
    require(assets.is_dir(), "missing asset directory")
    actual = {p.name for p in assets.iterdir()}
    require(set(names.assets) <= actual <= names.published,
            "incomplete or unexpected software release asset set")
    require(destination not in {assets / a for a in (*names.assets, "SHA256SUMS")}, "output overlaps a release asset")
    require(all((assets / a).is_file() and not (assets / a).is_symlink() for a in actual), "invalid asset file")
    snapshots = {a: (assets/a).read_bytes() for a in names.assets}
    inv = Inventory()
    origin = inv.pkg("Source", src.commit, "XPlat source", src.commit, location=src.location)
    packages = {}
    for a in names.assets:
        packages[a] = inv.pkg("Asset", a, a, names.product_version if a == names.product else names.version, digest=sha(snapshots[a]))
        inv.relations.add(("SPDXRef-DOCUMENT", "DESCRIBES", packages[a]))
        inv.relations.add((packages[a], "GENERATED_FROM", origin))
    wheel_files = read_zip(snapshots[names.wheel])
    sdist_files = check_distributions(src, wheel_files, snapshots[names.sdist])
    for prefix, name, files in (("wheel", names.wheel, wheel_files), ("sdist", names.sdist, sdist_files)):
        for path, data in files.items():
            inv.file(f"{prefix}/{path}", data, packages[name])
    proof = read_zip(snapshots[names.proof])
    matrix = check_proof(src, proof, inv, packages[names.proof])
    sdk_files = unpack_sdk(snapshots[names.sdk], names.sdk.removesuffix(".tar.gz"))
    sdk_authorities = sdk_sources(src.blob)
    require(set(sdk_files) == set(sdk_authorities), "C SDK source inventory differs")
    for path, data in sdk_files.items():
        require(data == src.blob(sdk_authorities[path]), "C SDK source drift: " + path)
        inv.file("c-sdk/" + path, data, packages[names.sdk])
    platform_files = unpack_sdk(snapshots[names.platform], names.platform.removesuffix(".tar.gz"))
    platform_authorities = platform_sources(src.blob)
    require(set(platform_files) == set(platform_authorities), "platform data inventory differs")
    for path, data in platform_files.items():
        require(data == src.blob(platform_authorities[path]), "platform data drift: " + path)
        inv.file("platform-bundle/" + path, data, packages[names.platform])
    platform = json_data(proof["platform-consumer.json"])
    require(platform.keys() == {"archive_sha256", "host_image_sha256", "executed"}
            and platform["archive_sha256"] == sha(snapshots[names.platform])
            and platform["executed"] is True and re.fullmatch("[a-f0-9]{64}", platform["host_image_sha256"]),
            "invalid relocated platform consumer receipt")
    require(snapshots["release-notes.md"] == src.blob(names.notes), "release notes differ from source")
    tools = json_data(proof["distribution-toolchain.json"])
    require(tools["source_date_epoch"] == src.epoch and tools["wheel_umask"] == "022",
            "incomplete distribution tool lock")
    if src.git("ls-tree", src.commit, PACKAGING_LOCK):
        build_lock = src.blob(PACKAGING_LOCK)
        require(tools["package_lock_sha256"] == sha(build_lock) and tools["packages"] == packaging_versions(build_lock),
                "distribution packages differ from the committed packaging lock")
    else:
        require(set(tools["packages"]) == {"build", "pip", "setuptools", "wheel"}, "incomplete distribution tool lock")
    for tool, version in {"Python": tools["python"], **tools["packages"]}.items():
        require(isinstance(version, str) and version.strip(), "missing distribution tool version")
        tool_id = inv.pkg("PackagingTool", tool + version, tool, version)
        for artifact in (names.wheel, names.sdist):
            inv.relations.add((tool_id, "BUILD_DEPENDENCY_OF", packages[artifact]))
    sdk = json_data(proof["sdk-consumer.json"])
    product = json_data(proof["product-consumer.json"])
    require(sdk["archive_sha256"] == sha(snapshots[names.sdk]) and sdk["executed"] is True and
            re.fullmatch("[a-f0-9]{64}", sdk["link_demo_stdout_sha256"]) and
            sdk["link_demo_stdout_sha256"] == sdk["installed_demo_stdout_sha256"] and
            sdk["suites"] == ["sdk/test", "components/stream-transfer/test", "installed-static-library"],
            "invalid C SDK consumer receipt")
    require(product == {"archive_sha256": sha(snapshots[names.product]), "images": 4,
                        "verified_from_installed_wheel": True}, "invalid product consumer receipt")
    reports = target_evidence(matrix, proof.__getitem__)
    summary = summaries(names.version, src.commit, json_data(proof["matrix/inventory.json"]), reports,
                        json_data(proof["core-coverage.json"]), sdk, product)
    for filename, report in zip(("support-matrix.json", "qualification.json"), summary):
        require(snapshots[filename] == encoded(report), filename + " disagrees with execution receipts")
    kernel = shipped_archives(src, inv, packages)
    robot(src, inv, packages[names.product], snapshots[names.product], read_zip(snapshots[names.product]), matrix, origin, kernel)
    data = inv.document(src)
    if "SHA256SUMS" in actual:
        entries = (assets / "SHA256SUMS").read_text(encoding="ascii").splitlines()
        hashes = [re.fullmatch(r"([a-f0-9]{64})  ([A-Za-z0-9_.-]+)", line) for line in entries]
        require(all(hashes) and sorted(match[2] for match in hashes) == sorted((*names.assets, names.spdx)),
                "invalid published SHA256SUMS")
        for match in hashes:
            name = match[2]
            expected(data if name == names.spdx else snapshots[name], match[1], "published " + name)
        if names.spdx in actual:
            require((assets / names.spdx).read_bytes() == data, "published SPDX document mismatch")
    publish(destination, data, assets, actual, snapshots)
    return data


def publish(destination, data, assets, initial_names, snapshots):
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=destination.parent) as stage:
        path = Path(stage)/"spdx.json"
        path.write_bytes(data)
        require({p.name for p in assets.iterdir() if p != Path(stage)} == initial_names,
                "release asset set changed during inventory")
        for a, raw in snapshots.items():
            require((assets / a).is_file() and not (assets / a).is_symlink()
                    and (assets / a).read_bytes() == raw, "asset changed during inventory: " + a)
        path.replace(destination)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--revision", required=True)
    parser.add_argument("--assets", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    try:
        result = generate(args.revision, args.assets.resolve(), args.output.absolute())
        print("SPDX 2.3 SHA-256", sha(result))
    except (BadZipFile, csv.Error, configparser.Error, KeyError, OSError, ValueError, TypeError,
            tarfile.TarError, subprocess.SubprocessError) as error:
        sys.exit("SBOM rejected: " + str(error))
