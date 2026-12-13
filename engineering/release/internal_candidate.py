#!/usr/bin/env python3
"""Rebuild or compare the internal software candidate. This entry point cannot publish."""
import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
if not __package__:
    sys.path[:0] = [str(ROOT), str(ROOT / "host/src")]

from engineering.ci.robot_joint import joint_trial
from engineering.release.internal_environment import environment, verify_environment, verify_tools
from engineering.release.linked_inventory import image_inventory
from engineering.release.rc_inventory import KERNEL, KERNEL_COMMIT, UNKNOWN, identifier, json_data, require
from engineering.release.release_layout import PACKAGING_LOCK, Source, packaging_versions
from engineering.release.release_sbom import Inventory, check_distributions, read_zip, sha
from engineering.release.software_release import archive_evidence, exercise_platform, exercise_sdk, run
from xplat_engine.infrastructure.files import encoded, file_hash


PRODUCT = "products/stm32-robot-controller/product.json"
INPUTS = "inputs-and-attribution.zip"
LOCKS = ("platform/dependencies/sdk/releases.json", "platform/dependencies/upstream.lock.json",
         "platform/hardware/stm32-packs.json", "platform/hardware/stm32-probes.json",
         "examples/ecosystem/components.lock", "engineering/governance/distribution-authorization.json",
         PACKAGING_LOCK, "engineering/ci/ci/arm-tools.sha256", "engineering/ci/ci/esp-idf55-extra-python312-linux.txt",
         "engineering/ci/ci/esp-idf-python312-ubuntu24.txt", "engineering/ci/ci/wheel-build-python312-ubuntu24.txt")


def distributions(src, out, work, interpreter, env):
    layout = src.layout
    run([interpreter, "-I", "engineering/ci/ci/native-python-inputs.py", "--verify-installed", PACKAGING_LOCK], ROOT, env)
    run([interpreter, "-I", "-m", "build", "--no-isolation", "--sdist", "--outdir", out], ROOT, env)
    run([interpreter, "-I", "-m", "pip", "wheel", "--no-deps", "--no-build-isolation", "--no-index", "--no-cache-dir",
         "--wheel-dir", out, out / layout.sdist], work, env)
    check_distributions(src, read_zip((out / layout.wheel).read_bytes()), (out / layout.sdist).read_bytes())
    venv = work / "external"
    run([interpreter, "-I", "-m", "venv", "--without-pip", venv], work, env)
    run([interpreter, "-I", "-m", "pip", "--python", venv / "bin/python", "install",
         "--no-index", "--no-deps", out / layout.wheel], work, env)
    sdk = exercise_sdk(ROOT, out, layout, work, env, src.epoch)
    platform = exercise_platform(src, out, layout, work, venv / "bin/xplat", env)
    return dict(sdk=sdk, platform=platform)


def verify_joint(src, consumer, joint):
    """Bind the trial to the selected product and execute the same workers again."""
    prefix = Path(PRODUCT).parent.as_posix() + "/"
    expected = {p.removeprefix(prefix): sha(src.blob(p)) for p in
                src.git("ls-tree", "-r", "--name-only", src.commit, "--", prefix).decode().splitlines()}
    sources = {p.relative_to(consumer).as_posix(): file_hash(p) for p in consumer.rglob("*")
               if p.is_file() and p.relative_to(consumer).parts[0] != "vendor"}
    require(sources == expected, "joint consumer differs from selected source")
    packages = json_data(src.blob("platform/dependencies/upstream.lock.json"))["packages"]
    for package in ("xlink.compact", "nexus.algorithms.crc"):
        for relative, item in packages[package]["files"].items():
            require(file_hash(consumer / "vendor" / package / relative) == item["sha256"],
                    "joint component differs from locked source")
    observed = joint_trial(consumer)
    require(observed["observations"] and observed == joint, "joint software execution differs")


def tested_product(src, fleet, out, frozen, env):
    product = json_data(src.blob(PRODUCT))
    name = product["id"] + "-" + product["version"] + ".zip"
    report = json_data((fleet / "report.json").read_bytes())
    archive = out / name
    shutil.copyfile(fleet / "build" / name, archive)
    require(report["archive"] == file_hash(archive) and report["public_distribution"] == "BLOCKED"
            and report["physical_hardware"] == "NOT_EVALUATED", "invalid product receipt")
    require(set(report["images"]) == {"chassis", "left", "right", "power", "linux", "gateway"},
            "incomplete fleet")
    joint = report.get("joint", {})
    verify_joint(src, fleet / "consumer", joint)
    run([sys.executable, "xplat.py", "verify", "--product", fleet / "consumer/product.json",
         "--out-dir", fleet / "build", "--archive", archive, "--sha256", report["archive"]], ROOT, env)
    files = read_zip(archive.read_bytes())
    require(product == json_data(files["product.json"]), "wrong product descriptor")
    for row in product["images"]:
        node = row["node"]
        prefix = "images/" + row["id"] + "/"
        result = json_data(files[prefix + "test-result.json"])
        lock = json_data(files[prefix + "platform.lock"])
        require(lock["engine"] and all(sha(src.blob(k)) == v for k, v in lock["engine"].items()),
                "product built with different Host sources")
        verify_tools(frozen, lock["tools"])
        actual = dict(target=row["target"], result=result, elf=sha(files[prefix + "app.elf"]))
        require(report["images"][node] == actual and result.get("exit_code") == 0 and result.get("passed", True) is True
                and result["level"] == ("host" if node == "linux" else "model"), "wrong execution evidence: " + node)
        if node in ("left", "right"):
            proof = report["development_update"][node]
            require(proof["authenticated"] is True and proof["damaged_payload"] == "rejected"
                    and proof["manifest"]["payload_digest"] == sha(files[prefix + "app.bin"]),
                    "invalid development update trial: " + node)
    return archive, files, dict(archive=report["archive"], images=report["images"], joint=joint,
                                development_update={key: dict(authenticated=True, damaged_payload="rejected",
                                                              payload_digest=report["development_update"][key]["manifest"]["payload_digest"])
                                                    for key in ("left", "right")})


def declarations(src, inv, main):
    """Registry availability does not imply a binary contribution."""
    registry = json_data(src.blob(LOCKS[0]))
    upstream = json_data(src.blob(LOCKS[1]))["packages"]
    for key, item in registry["packages"].items():
        package = inv.pkg("Package", key, key, item.get("version", item["commit"]), location=item["source"],
                          declared=item["license"]["spdx"], digest=item["sha256"], details=item["commit"])
        inv.relations.add((package, "OPTIONAL_DEPENDENCY_OF", main))
    for key, item in registry["releases"].items():
        sdk = inv.pkg("Registry", key, key, key.split("@")[1], location=item.get("source", UNKNOWN),
                      digest=item.get("sha256"), details="Supported SDK: " + item.get("commit", ""))
        inv.relations.add((sdk, "OPTIONAL_DEPENDENCY_OF", main))
        for member in item.get("components", {}).values():
            inv.relations.add((sdk, "DEPENDS_ON", identifier("Package", member["package"])))
    for key, item in upstream.items():
        location = "git+https://github.com/" + item["repository"] + ".git@" + item["commit"]
        package = inv.pkg("Upstream", key, key, item["version"], location=location, declared=item["license"])
        inv.relations.add((package, "OPTIONAL_DEPENDENCY_OF", main))
    kernel = inv.pkg("Source", KERNEL_COMMIT, "FreeRTOS-Kernel", "V11.1.0",
                     location="git+https://github.com/FreeRTOS/FreeRTOS-Kernel.git@" + KERNEL_COMMIT,
                     declared="MIT", digest=sha(src.blob(KERNEL)))
    inv.relations.add((kernel, "OPTIONAL_DEPENDENCY_OF", main))
    for name, version in packaging_versions(src.blob(PACKAGING_LOCK)).items():
        package = inv.pkg("Wheel", name, name, version, location=f"https://pypi.org/project/{name}/{version}/")
        inv.relations.add((package, "BUILD_TOOL_OF", main))
    return dict(sdk_licenses={k: v["license"] for k, v in registry["packages"].items()}, upstream=upstream)


def asset(inv, src, path):
    entry = inv.pkg("Asset", path.name, path.name, src.layout.version,
                    digest=file_hash(path), details="Internal software candidate; public distribution blocked.")
    inv.relations.add(("SPDXRef-DOCUMENT", "DESCRIBES", entry))
    inv.relations.add((entry, "GENERATED_FROM", identifier("Source", src.commit)))
    return entry


def inventory(src, out, work, archive, files, inputs, frozen, consumers):
    inv = Inventory()
    main = inv.pkg("Source", src.commit, "XPlat", src.layout.version, location=src.location, details=src.commit)
    inv.relations.add(("SPDXRef-DOCUMENT", "DESCRIBES", main))
    licenses = declarations(src, inv, main)
    terms = {f"licenses/{p.name}": src.blob("licenses/" + p.name) for p in sorted((ROOT / "licenses").iterdir())
             if p.is_file()}
    terms.update({k: v for k, v in files.items() if k.startswith("notices/")})
    product = asset(inv, src, archive)
    for name, raw in files.items():
        inv.file(archive.name + "/" + name, raw, product)
    images = {row["id"]: image_inventory(src, inv, product, row["id"], files, inputs, terms)
              for row in json_data(src.blob(PRODUCT))["images"]}
    evidence = {key: src.blob(key) for key in LOCKS}
    evidence.update(terms, **{"environment.json": encoded(frozen), "consumers.json": encoded(consumers)})
    base = work / "inputs"
    for key, data in evidence.items():
        (base / key).parent.mkdir(parents=True, exist_ok=True)
        (base / key).write_bytes(data)
    archive_evidence(base, out / INPUTS)
    licenses.update(source_revision=src.commit, public_distribution="BLOCKED", attribution=INPUTS,
                    images=images, notices={key: sha(data) for key, data in terms.items()},
                    boundaries=["Internal software use only. Hardware and production not evaluated.",
                                "NOASSERTION confers no rights. Review individual upstream terms before redistribution.",
                                "Reacquire tools and SDKs from verified, authorized inputs."])
    (out / "license-inventory.json").write_bytes(encoded(licenses))
    for path in sorted(out.iterdir()):
        holder = asset(inv, src, path)
        if path.name == INPUTS:
            for key, data in evidence.items():
                inv.file("inputs-and-attribution/" + key, data, holder)
    ids = set(inv.packages) | set(inv.files) | {"SPDXRef-DOCUMENT"}
    require(all(a in ids and b in ids for a, _, b in inv.relations), "dangling SPDX relation")
    (out / src.layout.spdx).write_bytes(inv.document(src))


def assemble(src, out, work, args, frozen):
    env = dict(os.environ, PIP_CONFIG_FILE=os.devnull, PYTHONPATH="")
    layout = src.layout
    label = f"xplat-v{layout.version}"
    out.mkdir()
    require(src.commit in (args.docs / "index.html").read_text(), "documentation revision mismatch")
    archive, files, receipt = tested_product(src, args.fleet, out, frozen, env)
    consumers = distributions(src, out, work, args.pack_python, env)
    consumers["product"] = receipt
    with (out / f"{label}-source.tar.gz").open("wb") as target:
        subprocess.run(["git", "archive", "--format=tar.gz", f"--prefix={label}-source/", src.commit],
                       cwd=ROOT, stdout=target, env=env, check=True)
    archive_evidence(args.docs, out / f"{label}-documentation.zip")
    (out / "release-notes.md").write_bytes(src.blob(layout.notes))
    inventory(src, out, work, archive, files, args.inputs, frozen, consumers)
    manifest = dict(version=layout.version, source_revision=src.commit, scope="internal-software-candidate",
                    source_tree=src.git("rev-parse", src.commit + "^{tree}").decode().strip(),
                    public_distribution="BLOCKED", product=archive.name, environment_sha256=sha(encoded(frozen)),
                    assets={p.name: dict(bytes=p.stat().st_size, sha256=file_hash(p)) for p in sorted(out.iterdir())})
    (out / "manifest.json").write_bytes(encoded(manifest))
    checksums = "".join(file_hash(p) + "  " + p.name + "\n" for p in sorted(out.iterdir()))
    (out / "SHA256SUMS").write_text(checksums)
    require(len(list(out.iterdir())) == 13, "wrong candidate asset count")


def compare(expected, observed):
    require(expected.is_dir() and all(p.is_file() and not p.is_symlink() for p in expected.iterdir()),
            "invalid candidate directory")
    def hashes(root):
        return {p.name: file_hash(p) for p in root.iterdir()}
    first, second = hashes(expected), hashes(observed)
    drift = sorted(k for k in first.keys() | second.keys() if first.get(k) != second.get(k))
    require(not drift, "different candidate assets: " + ", ".join(drift))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    for action in ("out", "verify", "check-environment"):
        mode.add_argument("--" + action, type=Path)
    for key in ("docs", "fleet", "inputs", "pack-python"):
        parser.add_argument("--" + key, type=Path, required=key in ("inputs", "pack-python"))
    args = parser.parse_args()
    src = Source("HEAD")
    require(not src.git("status", "--porcelain"), "internal candidate requires a clean checkout")
    args.pack_python = args.pack_python.absolute()
    args.inputs = args.inputs.resolve(strict=True)
    frozen = environment(src, args.inputs, args.pack_python)
    destination = (args.out or args.verify or args.check_environment).resolve()
    require(not destination.is_relative_to(ROOT), "candidate must be outside the checkout")
    if args.out:
        require(not destination.exists() and not args.out.is_symlink(), "use a new candidate directory")
    else:
        prior = read_zip((destination / INPUTS).read_bytes())
        verify_environment(frozen, json_data(prior["environment.json"]))
        if args.check_environment:
            print("Environment matches", src.commit, sha(encoded(frozen)))
            return
    require(args.docs and args.fleet, "both --docs and --fleet are required to rebuild")
    args.docs, args.fleet = args.docs.resolve(strict=True), args.fleet.resolve(strict=True)
    with tempfile.TemporaryDirectory(dir=destination.parent) as tmp:
        work = Path(tmp)
        staged = work / "candidate"
        assemble(src, staged, work, args, frozen)
        require(not src.git("status", "--porcelain") and src.git("rev-parse", "HEAD").decode().strip() == src.commit,
                "source changed during assembly")
        if args.verify:
            compare(destination, staged)
        else:
            staged.rename(destination)
    print("Verified" if args.verify else "Assembled", src.commit, file_hash(destination / "SHA256SUMS"))


if __name__ == "__main__":
    main()
