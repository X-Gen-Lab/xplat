#!/usr/bin/env python3
"""Assemble a software candidate from an immutable revision or promote its verified assets."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parents[2]
if not __package__:
    checkout = Path(__file__).resolve().parents[2]
    sys.path[:0] = [str(checkout), str(checkout / "host/src")]

from engineering.release.release_layout import (PACKAGING_LOCK, Source, build_sdk, packaging_versions,
                                                platform_sources, sdk_sources, summaries, target_evidence, unpack_sdk)
from engineering.release.release_matrix import encoded
from engineering.release.release_sbom import generate


def run(args, directory, env):
    subprocess.run(list(map(str, args)), cwd=directory, env=env, check=True)


def archive_evidence(base, path):
    with ZipFile(path, "w") as archive:
        for source in sorted(base.rglob("*")):
            if source.is_file():
                info = ZipInfo(source.relative_to(base).as_posix(), (1980, 1, 1, 0, 0, 0))
                info.create_system = 3
                info.external_attr = 0o100644 << 16
                archive.writestr(info, source.read_bytes(), compress_type=ZIP_DEFLATED)


def exercise_sdk(src, assets, names, work, env, epoch):
    def blob(name):
        return (src / name).read_bytes()
    root = names.sdk.removesuffix(".tar.gz")
    archive = build_sdk(blob, sdk_sources(blob), root, epoch)
    (assets / names.sdk).write_bytes(archive)
    consumer = work / "standalone-c-sdk"
    for name, data in unpack_sdk(archive, root).items():
        target = consumer / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    run(["make", "-C", "sdk", "test"], consumer, env)
    run(["make", "-C", "components/stream-transfer", "test"], consumer, env)
    executable = consumer / "demo"
    run(["make", "-C", "sdk", "app", "OUT=" + str(executable)], consumer, env)
    built = subprocess.check_output([executable], cwd=consumer, env=env)
    prefix = work / "c-install"
    run(["make", "-C", "sdk", "install", "PREFIX=" + str(prefix)], consumer, env)
    # The second program sees only the destination prefix, just as a downstream product does.
    source = work / "host_demo.c"
    shutil.copyfile(consumer / "sdk/examples/host_demo.c", source)
    run(["cc", "-std=c99", "-Werror", "-I", prefix / "include", source, "-L", prefix / "lib",
         "-lxplat_link", "-o", work / "installed-demo"], work, env)
    installed = subprocess.check_output([work / "installed-demo"], cwd=work, env=env)
    if not built or built != installed:
        raise ValueError("standalone SDK install and source consumers disagree")
    return {"archive_sha256": sha256(archive).hexdigest(), "executed": True,
            "link_demo_stdout_sha256": sha256(built).hexdigest(),
            "installed_demo_stdout_sha256": sha256(installed).hexdigest(),
            "suites": ["sdk/test", "components/stream-transfer/test", "installed-static-library"]}


def exercise_platform(source, assets, names, work, cli, env):
    root = names.platform.removesuffix(".tar.gz")
    payload = build_sdk(source.blob, platform_sources(source.blob), root, source.epoch)
    (assets / names.platform).write_bytes(payload)
    data = work / "relocated-platform"
    for name, raw in unpack_sdk(payload, root).items():
        target = data / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(raw)
    consumer = work / "relocated-platform-consumer"
    trial = dict(env, XPLAT_ROOT=str(data))
    run([cli, "init", consumer, "--template", "host"], work, trial)
    run([cli, "configure"], consumer, trial)
    run([cli, "test", "--locked"], consumer, trial)
    verified = subprocess.check_output([cli, "verify", "--require-test"], cwd=consumer, env=trial)
    record = json.loads(verified)
    if record.get("verified") is not True or record.get("test_current") is not True:
        raise ValueError("relocated platform failed the installed Host execution check")
    return {"archive_sha256": sha256(payload).hexdigest(), "host_image_sha256": record["files"]["app.elf"],
            "executed": True}


def verify(revision, assets):
    """Promotion requires a closed asset set, semantic verification, and independent sign-off."""
    src = Source(revision)
    assets = assets.resolve()
    if not assets.is_dir() or {p.name for p in assets.iterdir()} != src.layout.published:
        raise ValueError("published asset set is incomplete or unexpected")
    with tempfile.TemporaryDirectory(prefix="xplat-promote-") as tmp:
        generated = Path(tmp) / "verified.spdx.json"
        generate(src.commit, assets, generated)
        if generated.read_bytes() != (assets / src.layout.spdx).read_bytes():
            raise ValueError("published SPDX differs from independent reconstruction")
    # The governance CLI delegates promotion to this same verifier. Calling its
    # read-only checks directly keeps both user entry points on one fail-closed path.
    from engineering.governance import governance
    governance.check(ROOT, src.commit, "release")
    governance.verify_assets(assets, {"version": src.layout.version}, src.commit)
    print(f"Verified software release {src.layout.version} at {src.commit}")


def release(revision, destination, native):
    rev = subprocess.check_output(["git", "rev-parse", "--verify", "--end-of-options", revision + "^{commit}"],
                                  cwd=ROOT, text=True).strip()
    epoch = int(subprocess.check_output(["git", "show", "-s", "--format=%ct", rev], cwd=ROOT))
    env = dict(os.environ, SOURCE_DATE_EPOCH=str(epoch), PIP_NO_INDEX="1", PYTHONHASHSEED="0", TZ="UTC")
    env["XPLAT_PACKAGING_PYTHON"] = str(Path(env.get("XPLAT_PACKAGING_PYTHON", sys.executable)).absolute())
    destination = destination.resolve()
    native = native.resolve()
    if not native.is_dir():
        raise ValueError(f"missing native execution receipts: {native}")
    if destination.exists():
        raise ValueError(f"release output already exists: {destination}")
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=destination.parent, prefix=".xplat-release-") as temp:
        work = Path(temp)
        src = work / "checkout"
        run(["git", "clone", "-q", "--no-local", "--no-checkout", ROOT, src], work, env)
        run(["git", "checkout", "-q", "--detach", rev], src, env)
        # Load the assembler, SDK rules and receipt schemas from the requested revision;
        # changes in the caller's checkout cannot change the qualified inputs.
        runner = ("import sys; from pathlib import Path; from engineering.release.software_release import assemble; "
                  "assemble(Path(sys.argv[1]), Path(sys.argv[2]))")
        run([sys.executable, "-c", runner, work, native], src, dict(env, PYTHONPATH=str(src / "host/src")))
        (work / "assets").rename(destination)
        print(f"Candidate at {rev} written to {destination}")


def assemble(work, native):
    src = Path.cwd()
    source = Source("HEAD")
    rev, names, epoch = source.commit, source.layout, source.epoch
    env = dict(os.environ)
    env["PIP_CONFIG_FILE"] = os.devnull
    packaging = Path(env.get("XPLAT_PACKAGING_PYTHON", sys.executable))
    locked_tools = source.blob(PACKAGING_LOCK)
    run([packaging, "-I", "engineering/ci/ci/native-python-inputs.py", "--verify-installed", PACKAGING_LOCK], src, env)
    packaging_version = subprocess.check_output([packaging, "-I", "-c",
        "import sys; print(sys.version.split()[0])"], env=env, text=True).strip()
    assets, evidence = work / "assets", work / "proof"
    assets.mkdir()
    evidence.mkdir()
    run([packaging, "-I", "-m", "build", "--no-isolation", "--sdist", "--outdir", assets], src, env)
    sdist, = assets.glob("*.tar.gz")
    run([packaging, "-I", "-m", "pip", "wheel", "--no-deps", "--no-build-isolation", "--no-index",
         "--no-cache-dir", "--wheel-dir", assets, sdist], work, env)
    wheel, = assets.glob("*.whl")
    venv = work / "venv"
    run([sys.executable, "-m", "venv", "--without-pip", venv], work, env)
    run([packaging, "-I", "-m", "pip", "--python", venv / "bin/python", "install", "--no-index",
         "--no-deps", wheel], work, env)
    consumer_env = {k: v for k, v in env.items() if k not in {"XPLAT_ROOT", "PYTHONPATH"}}
    cli, product, product_out = venv / "bin/xplat", work / names.product_id / "product.json", work / "robot-out"
    run([cli, "init", product.parent, "--template", "robot"], work, consumer_env)
    for operation in ("configure", "build", "test", "package"):
        args = [cli, operation, "--product", product, "--out-dir", product_out]
        if operation != "configure":
            args.append("--locked")
        run(args, work, consumer_env)
    product_asset = assets / names.product
    shutil.copyfile(product_out / product_asset.name, product_asset)
    shipped = work / "delivered-product.json"
    with ZipFile(product_asset) as package:
        shipped.write_bytes(package.read("product.json"))
    run([cli, "verify", "--product", shipped, "--archive", product_asset, "--sha256",
         sha256(product_asset.read_bytes()).hexdigest()], work, consumer_env)
    run([sys.executable, "engineering/release/release_matrix.py", "--out", evidence / "matrix", "--with-ch32",
         "--native-evidence", native], src, env)
    run([sys.executable, "engineering/release/release_coverage.py", "--output", evidence / "core-coverage.json"], src, env)
    shutil.copytree(src / "licenses", evidence / "licenses")
    sdk_receipt = exercise_sdk(src, assets, names, work, consumer_env, epoch)
    platform_receipt = exercise_platform(source, assets, names, work, cli, consumer_env)
    images = json.loads(shipped.read_bytes())["images"]
    product_receipt = {"archive_sha256": sha256(product_asset.read_bytes()).hexdigest(), "images": len(images),
                       "verified_from_installed_wheel": True}
    (evidence / "distribution-toolchain.json").write_bytes(encoded({
        "source_date_epoch": epoch, "wheel_umask": "022", "python": packaging_version,
        "package_lock_sha256": sha256(locked_tools).hexdigest(), "packages": packaging_versions(locked_tools)}))
    (evidence / "sdk-consumer.json").write_bytes(encoded(sdk_receipt))
    (evidence / "platform-consumer.json").write_bytes(encoded(platform_receipt))
    (evidence / "product-consumer.json").write_bytes(encoded(product_receipt))
    (evidence / "revision.json").write_bytes(encoded({"revision": rev, "version": names.version,
        "physical_runs": 0, "scope": "software engineering release"}))
    inventory = json.loads((evidence / "matrix/inventory.json").read_bytes())
    coverage = json.loads((evidence / "core-coverage.json").read_bytes())
    reports = target_evidence(inventory["targets"], lambda name: (evidence / name).read_bytes())
    matrix, qualification = summaries(names.version, rev, inventory, reports, coverage, sdk_receipt, product_receipt)
    (assets / "support-matrix.json").write_bytes(encoded(matrix))
    (assets / "qualification.json").write_bytes(encoded(qualification))
    shutil.copyfile(src / names.notes, assets / "release-notes.md")
    archive_evidence(evidence, assets / names.proof)
    run([sys.executable, "engineering/release/release_sbom.py", "--revision", rev, "--assets", assets,
         "--output", assets / names.spdx], src, env)
    sums = "".join(f"{sha256(p.read_bytes()).hexdigest()}  {p.name}\n" for p in sorted(assets.iterdir()))
    (assets / "SHA256SUMS").write_text(sums)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--revision", default="HEAD")
    operation = parser.add_mutually_exclusive_group(required=True)
    operation.add_argument("--out", type=Path, help="assemble a candidate into a new directory")
    operation.add_argument("--verify", type=Path, help="verify and apply the release gate to existing assets")
    parser.add_argument("--native-evidence", type=Path, help="directory of native model receipts at this revision")
    args = parser.parse_args()
    try:
        if args.verify:
            verify(args.revision, args.verify)
        else:
            if args.native_evidence is None:
                parser.error("candidate assembly requires --native-evidence from the ESP-IDF and Zephyr model runs")
            release(args.revision, args.out, args.native_evidence)
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        sys.exit(f"Release failed: {error}")
