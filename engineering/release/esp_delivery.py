#!/usr/bin/env python3
"""Verify and assemble the separate, internal ESP evidence set from two frozen builds."""
import argparse
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import tempfile
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parents[2]
if not __package__:
    sys.path[:0] = [str(ROOT), str(ROOT / "host/src")]

from engineering.release.esp_matrix import PROJECTS, record, targets
from engineering.release.rc_inventory import relative
from engineering.release.release_layout import Source
from engineering.release.release_matrix import digest, document, encoded, require
from engineering.release.release_sbom import Inventory, read_zip, sha
from xplat_engine.build.idf import export_components
from xplat_engine.model.idf import vendor_solution, verify_metadata, verify_registry
from xplat_engine.verification.images import tested_image


def archive(path, members):
    with ZipFile(path, "x") as output:
        for name, value in sorted(members.items()):
            item = ZipInfo(relative(name), (1980, 1, 1, 0, 0, 0))
            item.external_attr = (stat.S_IFREG | 0o644) << 16
            output.writestr(item, value, compress_type=ZIP_DEFLATED, compresslevel=9)
    require(read_zip(path.read_bytes()) == members, f"archive round trip differs: {path.name}")


def identity(src):
    return {"commit": src.commit, "tree": src.git("rev-parse", src.commit + "^{tree}").decode().strip(),
            "project": "gateway"}


def cold_builds(src, first, second):
    """Two receipts are independent. All semantic records, including model observations, must match."""
    require(not first.samefile(second), "need two independent directories")
    results, attempts = [], {}
    source = ROOT / PROJECTS["gateway"]
    for directory in (first, second):
        matrix = document((directory / "matrix.json").read_bytes())
        require(matrix["source"] == identity(src) and not matrix["failures"] and
                set(matrix["images"]) == {t for t, _, _ in targets("gateway")}, "wrong or incomplete matrix")
        actual = {}
        folders = []
        for target, level, manifest in targets("gateway"):
            out = directory / target
            folders.append(out / "current")
            actual[target] = record(out, source / manifest, target, level)
            require(actual[target] == matrix["images"][target], f"matrix differs from generation: {target}")
            if level != "build":
                _, _, attempt = tested_image(out)
                history = attempts.setdefault(target, [])
                require(attempt and attempt not in history, f"{target}: repeated execution attempt")
                history.append(attempt)
        command = [sys.executable, source / "tests/shared.py", "--complete", *folders]
        linked = document(subprocess.check_output(command))
        require(linked == document((directory / "shared.json").read_bytes()), "shared symbol report differs")
        results.append((matrix, linked))
    require(results[0] == results[1], "independent firmware, compiler or observation mismatch")
    matrix, linked = results[0]
    return {"matrix.json": encoded(matrix), "shared.json": encoded(linked),
            "attempts.json": encoded({"host_scope": "independent directories, one Linux host", "attempts": attempts})}


def firmware_members(root, matrix):
    result = {}
    for target, row in matrix["images"].items():
        for name, expected in row["files"].items():
            data = (root / target / "current" / relative(name)).read_bytes()
            require(sha(data) == expected, f"{target}/{name}: changed after measurement")
            result[f"{target}/{name}"] = data
    return result


def component_members(src):
    project = ROOT / PROJECTS["gateway"] / "project.json"
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp) / "components"
        export_components(project, ROOT, ["link.codec", "contract.time", "contract.execution",
                                         "service.connectivity", "foundation.codec"], folder)
        result = {"components/" + p.relative_to(folder).as_posix(): p.read_bytes()
                  for p in folder.rglob("*") if p.is_file()}
    for name in ("CMakeLists.txt", "main/CMakeLists.txt", "main/component.json", "main/frame.cpp"):
        result[name] = src.blob(f"examples/native/esp-family/{name}")
    result["sdkconfig.defaults"] = src.blob("platform/providers/native/esp-idf/sdkconfig.defaults")
    result["INTEGRATION.md"] = src.blob("engineering/release/esp-idf-component.md")
    for name, data in result.items():
        if "/tree/platform/" in name:
            require(data == src.blob(name.split("/tree/platform/", 1)[1]), "modified SDK source: " + name)
    return result


def managed_members(src, caches):
    """Include recovery instructions, locks and notices, never copy the vendor package into XPlat."""
    members = {}
    pins = document(src.blob("engineering/ci/ci/managed-components.json"))
    require(caches.keys() == pins.keys(), "expected both managed component caches")
    for example, root in caches.items():
        raw = (root / "managed.json").read_bytes()
        require(sha(raw) == pins[example], f"{example}: prepared solution differs from reviewed registry pin")
        record = document(raw)
        target = document(src.blob("platform/targets/esp32c3-idf.json"))["config"]
        base = "examples/native/" + example + "/"
        request = src.blob(base + "idf_component.yml")
        require(record["target"] == target["board"] and record["sdk_commit"] == target["sdk_commit"]
                and record["schema"] == 2 and (root / "idf_component.yml").read_bytes() == request,
                f"{example}: wrong request or target")
        for key in ("dependencies.lock", "idf_component.yml", "managed.json"):
            data = raw if key == "managed.json" else (root / key).read_bytes()
            if key != "managed.json":
                require(sha(data) == record["metadata"][key], "changed registry metadata")
            members[f"{example}/{key}"] = data
        rows = record["components"]
        solution, edges = vendor_solution(root / "dependencies.lock", target, rows)
        for name, row in rows.items():
            verify_metadata(name, row, solution[name], edges[name])
            folder = root / name
            for file, expected in row["files"].items():
                path = folder / relative(file)
                require(path.resolve() == path and digest(path) == expected, f"changed vendor source: {file}")
            verify_registry(folder, row)
            for key in [*row["licenses"], "CHECKSUMS.json", "idf_component.yml"]:
                members[f"{example}/{name}/{key}"] = (folder / key).read_bytes()
    return members


def describe_lock(inv, holder, lock):
    tools = lock["tools"]
    if not tools.get("sdk"):
        return
    commit = tools["sdk"]["commit"]
    sdk = inv.pkg("SDK", commit, "ESP-IDF", commit, location="git+https://github.com/espressif/esp-idf.git@" + commit,
                  details="Gitlinks, configuration and build tool identities in each platform.lock.")
    inv.relations.add((holder, "DEPENDS_ON", sdk))
    compiler = tools["sdk_toolchain"]
    tool = inv.pkg("Compiler", tools["cc"]["sha256"], compiler["machine"], compiler["version"],
                   digest=tools["cc"]["sha256"], details="Build tool. SDK license field: " + compiler["license"])
    inv.relations.add((tool, "BUILD_TOOL_OF", holder))
    for dep in tools["python_distributions"]:
        package = inv.pkg("Python", dep["distribution"] + dep["sha256"], dep["distribution"], dep["version"],
                          digest=dep["sha256"], details="Installed distribution inventory hash from platform.lock.")
        inv.relations.add((package, "BUILD_DEPENDENCY_OF", holder))


def inventory(src, assets):
    inv = Inventory()
    origin = inv.pkg("Source", src.commit, "XPlat", src.commit, location=src.location)
    for file in sorted(assets):
        name = file.name
        holder = inv.pkg("ESP", name, name, src.layout.version, digest=digest(file),
                         details="Internal technical candidate. No public release or production authorization.")
        inv.relations.add(("SPDXRef-DOCUMENT", "DESCRIBES", holder))
        inv.relations.add((holder, "GENERATED_FROM", origin))
        for member, data in read_zip(file.read_bytes()).items():
            sid = inv.file(f"{name}/{member}", data, holder)
            if member.endswith("/platform.lock"):
                describe_lock(inv, holder, document(data))
            if member.endswith("/managed.json"):
                for key, row in document(data)["components"].items():
                    dep = inv.pkg("Registry", row["component_hash"], key.replace("__", "/"), row["version"],
                                  location=row["source"]["registry_url"],
                                  details="IDF component_hash=" + row["component_hash"] +
                                  ". Source content inventory and license paths are in " + member)
                    inv.relations.add((sid, "DEPENDS_ON", dep))
    return inv.document(src)


def assemble(src, first, second, product, product_sha256, caches, destination):
    require(src.git("rev-parse", "HEAD").decode().strip() == src.commit and not src.git("status", "--porcelain"),
            "assemble from a clean checkout of the specified revision")
    require(not os.path.lexists(destination), "choose an unused delivery directory")
    destination.parent.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory(dir=destination.parent) as temp:
        stage = Path(temp) / "assets"
        stage.mkdir()
        version = src.layout.version
        proof = cold_builds(src, first, second)
        archive(stage / f"xplat-esp-evidence-{version}.zip", proof)
        archive(stage / f"xplat-esp-firmware-{version}.zip",
                firmware_members(first, document(proof["matrix.json"])))
        archive(stage / f"xplat-idf-sdk-{version}.zip", component_members(src))
        archive(stage / f"xplat-managed-recovery-{version}.zip", managed_members(src, caches))
        gateway = stage / f"esp-robot-gateway-{version}.zip"
        shutil.copyfile(product, gateway)
        require(digest(gateway) == product_sha256, "gateway archive identity mismatch")
        subprocess.run([sys.executable, ROOT / "xplat.py", "verify", "--product",
                        ROOT / PROJECTS["gateway"] / "product.json", "--archive", gateway, "--sha256",
                        product_sha256], check=True)
        sbom = stage / f"xplat-native-{version}.spdx.json"
        sbom.write_bytes(inventory(src, stage.glob("*.zip")))
        sums = "".join(f"{digest(path)}  {path.name}\n" for path in sorted(stage.iterdir()))
        (stage / "SHA256SUMS").write_text(sums)
        verify(src, stage, sha(sums.encode()))
        stage.rename(destination)
    return sha(sums.encode())


def verify(src, folder, expected):
    require(digest(folder / "SHA256SUMS") == expected, "inventory identity mismatch")
    version = src.layout.version
    sbom = folder / f"xplat-native-{version}.spdx.json"
    expected_names = {f"{prefix}-{version}.zip" for prefix in ("xplat-esp-evidence", "xplat-esp-firmware",
                      "xplat-idf-sdk", "xplat-managed-recovery", "esp-robot-gateway")}
    require({p.name for p in folder.iterdir()} == expected_names | {sbom.name, "SHA256SUMS"}
            and all(p.is_file() and not p.is_symlink() for p in folder.iterdir()), "unexpected delivery inventory")
    checks = "".join(f"{digest(p)}  {p.name}\n" for p in sorted(folder.iterdir()) if p.name != "SHA256SUMS")
    require(checks.encode() == (folder / "SHA256SUMS").read_bytes(), "changed delivery bytes")
    require(inventory(src, folder.glob("*.zip")) == sbom.read_bytes(), "supplemental SPDX mismatch")
    proof = read_zip((folder / f"xplat-esp-evidence-{version}.zip").read_bytes())
    matrix = document(proof["matrix.json"])
    require(matrix["source"] == identity(src) and not matrix["failures"] and
            set(matrix["images"]) == {key for key, _, _ in targets("gateway")}, "different firmware source")
    actual = read_zip((folder / f"xplat-esp-firmware-{version}.zip").read_bytes())
    require({path: sha(data) for path, data in actual.items()} ==
            {f"{target}/{name}": digest for target, row in matrix["images"].items()
             for name, digest in row["files"].items()}, "firmware differs from independent matrices")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--revision", required=True)
    operation = parser.add_mutually_exclusive_group(required=True)
    operation.add_argument("--out", type=Path)
    operation.add_argument("--verify", type=Path)
    parser.add_argument("--sha256", required=True, help="expected gateway ZIP hash or verified SHA256SUMS hash")
    for name in ("first", "second", "gateway", "qr", "touch"):
        parser.add_argument("--" + name, type=Path)
    args = parser.parse_args()
    src = Source(args.revision)
    if args.verify:
        verify(src, args.verify.resolve(), args.sha256)
        print("Verified", args.sha256)
    else:
        if not all((args.first, args.second, args.gateway, args.qr, args.touch)):
            parser.error("--out requires --first --second --gateway --qr --touch")
        print("SHA256SUMS", assemble(src, args.first.resolve(), args.second.resolve(), args.gateway, args.sha256,
                                     {"managed-qr": args.qr.resolve(), "managed-touch": args.touch.resolve()},
                                     args.out.absolute()))
