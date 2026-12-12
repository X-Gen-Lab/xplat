#!/usr/bin/env python3
"""Verify and assemble the separate, internal ESP evidence set from two frozen builds."""
import argparse
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import tempfile
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parents[2]
if not __package__:
    sys.path[:0] = [str(ROOT), str(ROOT / "host/src")]

from engineering.release.esp_consumers import check_component_pair, compare_consumers, model_pair, validate_models
from engineering.release.esp_matrix import PROJECTS, execution, measure, record, targets
from engineering.release.rc_inventory import relative
from engineering.release.release_layout import Source
from engineering.release.release_matrix import digest, document, encoded, require
from engineering.release.release_sbom import Inventory, read_zip, sha
from xplat_engine.build.frozen import engine_fingerprint
from xplat_engine.build.idf import export_components
from xplat_engine.product.manifest import _manifest_path
from xplat_engine.resolver import resolve
from xplat_engine.model.idf import vendor_solution, verify_metadata, verify_registry


def archive(path, members):
    with ZipFile(path, "x") as output:
        for name, value in sorted(members.items()):
            item = ZipInfo(relative(name), (1980, 1, 1, 0, 0, 0))
            item.external_attr = (stat.S_IFREG | 0o644) << 16
            output.writestr(item, value, compress_type=ZIP_DEFLATED, compresslevel=9)
    require(read_zip(path.read_bytes()) == members, f"archive round trip differs: {path.name}")


def identity(src, project="gateway"):
    return {"commit": src.commit, "tree": src.git("rev-parse", src.commit + "^{tree}").decode().strip(),
            "project": project}


def distinct_outputs(first, second, target, files):
    """A different matrix root does not imply an independent compilation."""
    roots = []
    for side in (first, second):
        directory = side / target
        image = (directory / "current").resolve(strict=True)
        require(directory.resolve() == directory and image.parent == directory / "generations",
                f"{target}: generation outside independent build")
        roots.append(image)
    for name in files:
        require(not (roots[0] / relative(name)).samefile(roots[1] / name), f"{target}: shared artifact: {name}")


def check_attempts(matrix, pair):
    project = matrix["source"]["project"]
    require(isinstance(pair, list) and len(pair) == 2 and pair[0]["checkout"] != pair[1]["checkout"],
            "require two independent checkouts")
    operations, attempts = set(), set()
    for ledger in pair:
        require(ledger["source"] == matrix["source"] and ledger["builds"].keys() == matrix["images"].keys()
                and re.fullmatch("[0-9a-f]{64}", ledger["checkout"]), "wrong cold build provenance")
        for target, level, _ in targets(project):
            row = ledger["builds"][target]
            op = row["operation"]
            attempt = row["attempt"]
            require(re.fullmatch("[0-9a-f]{32}", op) and op not in operations and
                    type(row["elapsed_ns"]) is int and row["elapsed_ns"] > 0 and
                    re.fullmatch("[0-9a-f]{64}", row["log_sha256"]) and
                    row["manifest"] == matrix["images"][target]["files"]["manifest.json"] and
                    row["action"] == ("build" if level == "build" else "test"), f"{target}: wrong build operation")
            operations.add(op)
            if level == "build":
                require(attempt is None, f"{target}: unexpected test attempt")
            else:
                require(attempt and re.fullmatch("[0-9a-f]{32}", attempt) and attempt not in attempts,
                        f"{target}: repeated execution attempt")
                attempts.add(attempt)


def shared(folders):
    script = ROOT / PROJECTS["gateway"] / "tests/shared.py"
    return document(subprocess.check_output([sys.executable, script, "--complete", *folders]))


def cold_builds(src, first, second, project="gateway"):
    require(not first.samefile(second), "need two independent directories")
    source = ROOT / PROJECTS[project]
    results, ledgers = [], []
    for directory in (first, second):
        matrix = document((directory / "matrix.json").read_bytes())
        require(matrix["source"] == identity(src, project) and not matrix["failures"] and
                set(matrix["images"]) == {t for t, _, _ in targets(project)}, "wrong or incomplete matrix")
        ledger = document((directory / "builds.json").read_bytes())
        folders = []
        for target, level, manifest in targets(project):
            out = directory / target
            folders.append(out / "current")
            if directory == first:
                distinct_outputs(first, second, target, matrix["images"][target]["files"])
            actual = record(out, source / manifest, target, level)
            require(actual == matrix["images"][target], f"matrix differs from generation: {target}")
            require(all(ledger["builds"][target][k] == v for k, v in execution(out, target, level).items()),
                    f"{target}: changed cold build evidence")
        if project == "gateway":
            linked = shared(folders)
            require(linked == document((directory / "shared.json").read_bytes()), "different shared symbols")
        else:
            linked = None
        results.append((matrix, linked))
        ledgers.append(ledger)
    require(results[0] == results[1], "independent firmware, compiler or observation mismatch")
    matrix, linked = results[0]
    check_attempts(matrix, ledgers)
    # Both assemblers record both unmodified observations in canonical checkout order.
    proof = {"matrix.json": encoded(matrix),
             "attempts.json": encoded(sorted(ledgers, key=lambda row: row["checkout"]))}
    if linked:
        proof["shared.json"] = encoded(linked)
    return proof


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


def check_recovery(src, recovered):
    expected = {}
    for example, pin in document(src.blob("engineering/ci/ci/managed-components.json")).items():
        prefix = example + "/"
        expected[prefix + "managed.json"] = pin
        raw = recovered[prefix + "managed.json"]
        require(sha(raw) == pin, "wrong registry solution: " + example)
        metadata = document(raw)
        for name in ("dependencies.lock", "idf_component.yml"):
            expected[prefix + name] = metadata["metadata"][name]
        for name, row in metadata["components"].items():
            for key in [*row["licenses"], "CHECKSUMS.json", "idf_component.yml"]:
                expected[prefix + name + "/" + key] = row["files"][key]
    require({k: sha(v) for k, v in recovered.items()} == expected, "wrong managed recovery inventory")


def gateway_archive(side, version):
    return side / "product/verified" / f"esp-robot-gateway-{version}.zip"


def check_shared_image(key, inventory, matrix):
    # Both shared consumers are packaged from the exact same projects as
    # their matrix rows. Compare the whole set, including lock and receipts.
    if key in ("gateway-app", "linux-observer"):
        require(inventory == matrix, f"{key}: product and shared matrix differ")


def verify_product_source(src, package, matrix):
    members = read_zip(package.read_bytes())
    descriptor = ROOT / PROJECTS["gateway"] / "product.json"
    require(document(members["product.json"]) == document(src.blob(descriptor.relative_to(ROOT).as_posix())),
            "different product definition")
    expected = document(members["product.json"])["images"]
    inventory = document(members["inventory.json"])["images"]
    require(len(expected) == 6 and {row["id"] for row in expected} == inventory.keys(), "incomplete gateway product")
    for row in expected:
        key = row["id"]
        project = _manifest_path(row["project"], descriptor, ROOT)
        ir, _ = resolve(project, ROOT, target=row["target"], profile=row["profile"])
        require(document(members[f"images/{key}/build-ir.json"]) == ir and
                document(members[f"images/{key}/platform.lock"])["engine"] == engine_fingerprint(),
                f"{key}: product member differs from frozen inputs")
        shared = matrix["images"].get(row["target"], {})
        check_shared_image(key, inventory[key], shared.get("files"))


def collect(src, first, second):
    proof, firmware = {}, {}
    for project in ("gateway", "family"):
        prefix = "" if project == "gateway" else "family/"
        paired = cold_builds(src, first / project, second / project, project)
        matrix = document(paired["matrix.json"])
        members = firmware_members(first / project, matrix)
        proof.update({prefix + k: v for k, v in paired.items()})
        firmware.update({prefix + k: v for k, v in members.items()})
    proof["component.json"] = encoded(compare_consumers(src, (first, second)))
    for name in ("managed", "runtime"):
        proof[name + ".json"] = encoded(model_pair(src, name, (first, second)))
    return proof, firmware


def check_archived(src, proof, firmware, component_digest):
    required = {"component.json", "managed.json", "runtime.json", "shared.json",
                "attempts.json", "matrix.json", "family/attempts.json", "family/matrix.json"}
    require(set(proof) == required, "incomplete ESP evidence archive")
    components = document(proof["component.json"])
    check_component_pair(src, components, component_digest)
    for name in ("managed", "runtime"):
        validate_models(src, name, document(proof[name + ".json"]))
    checkouts, files = None, set()
    with tempfile.TemporaryDirectory() as tmp:
        for project in ("gateway", "family"):
            prefix = "" if project == "gateway" else "family/"
            matrix = document(proof[prefix + "matrix.json"])
            require(matrix["source"] == identity(src, project) and not matrix["failures"] and
                    set(matrix["images"]) == {k for k, _, _ in targets(project)}, "different firmware source")
            pair = document(proof[prefix + "attempts.json"])
            check_attempts(matrix, pair)
            builders = [row["checkout"] for row in pair]
            require(checkouts is None or checkouts == builders, "mixed builder pairs")
            checkouts = builders
            folders = []
            for target, level, manifest in targets(project):
                image = Path(tmp) / project / target
                image.mkdir(parents=True)
                folders.append(image)
                row = matrix["images"][target]
                for member in row["files"]:
                    require(relative(member) == Path(member).name, "expected flat image")
                    key = prefix + target + "/" + member
                    files.add(key)
                    (image / member).write_bytes(firmware[key])
                actual = measure(image, ROOT / PROJECTS[project] / manifest, target, level)
                require(actual == row, f"{project}/{target}: receipt differs from archived image")
            if project == "gateway":
                require(shared(folders) == document(proof["shared.json"]), "incorrect shared business evidence")
    require(files == firmware.keys(), "unexpected firmware archive inventory")


def assemble(src, first, second, product, product_sha256, caches, destination):
    require(src.git("rev-parse", "HEAD").decode().strip() == src.commit and not src.git("status", "--porcelain"),
            "assemble from a clean checkout of the specified revision")
    require(not os.path.lexists(destination), "choose an unused delivery directory")
    destination.parent.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory(dir=destination.parent) as temp:
        stage = Path(temp) / "assets"
        stage.mkdir()
        version = src.layout.version
        own = gateway_archive(first, version)
        peer = gateway_archive(second, version)
        require(product.samefile(own) and not own.samefile(peer) and digest(peer) == product_sha256,
                "need two independently built matching gateway products")
        proof, firmware = collect(src, first, second)
        archive(stage / f"xplat-esp-evidence-{version}.zip", proof)
        archive(stage / f"xplat-esp-firmware-{version}.zip", firmware)
        del firmware
        archive(stage / f"xplat-idf-sdk-{version}.zip", component_members(src))
        archive(stage / f"xplat-managed-recovery-{version}.zip", managed_members(src, caches))
        gateway = stage / f"esp-robot-gateway-{version}.zip"
        shutil.copyfile(product, gateway)
        require(digest(gateway) == product_sha256, "gateway archive identity mismatch")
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
    package = folder / f"xplat-idf-sdk-{version}.zip"
    require(read_zip(package.read_bytes()) == component_members(src), "SDK differs from frozen source")
    check_recovery(src, read_zip((folder / f"xplat-managed-recovery-{version}.zip").read_bytes()))
    check_archived(src, proof, read_zip((folder / f"xplat-esp-firmware-{version}.zip").read_bytes()), digest(package))
    gateway = gateway_archive(folder, version).name
    verify_product_source(src, folder / gateway, document(proof["matrix.json"]))
    subprocess.run([sys.executable, ROOT / "xplat.py", "verify", "--product",
                    ROOT / PROJECTS["gateway"] / "product.json", "--archive", folder / gateway, "--sha256",
                    digest(folder / gateway)], check=True)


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
