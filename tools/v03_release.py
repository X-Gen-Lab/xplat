#!/usr/bin/env python3
"""Create the public v0.3 software release from an immutable Git revision."""
import argparse
import gzip
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parents[1]
VERSION = "0.3.0"


def run(args, directory, env):
    subprocess.run(list(map(str, args)), cwd=directory, env=env, check=True)


def normalize_sdist(path, epoch):
    """Use the same gzip header, member identities and times on independent builders."""
    normalized = path.with_suffix(".partial")
    with tarfile.open(path, "r:gz") as src, normalized.open("wb") as raw:
        with gzip.GzipFile(filename="", fileobj=raw, mode="wb", mtime=epoch) as gz:
            with tarfile.open(fileobj=gz, mode="w", format=tarfile.PAX_FORMAT) as dst:
                for member in sorted(src, key=lambda item: item.name):
                    if not (member.isdir() or member.isfile()):
                        raise ValueError(f"unexpected sdist member {member.name}")
                    member.mtime, member.uid, member.gid = epoch, 0, 0
                    member.uname = member.gname = ""
                    member.pax_headers = {}
                    dst.addfile(member, src.extractfile(member) if member.isfile() else None)
    normalized.replace(path)


def archive_evidence(base, path):
    with ZipFile(path, "w") as archive:
        for source in sorted(base.rglob("*")):
            if source.is_file():
                info = ZipInfo(source.relative_to(base).as_posix(), (1980, 1, 1, 0, 0, 0))
                info.create_system = 3
                info.external_attr = 0o100644 << 16
                archive.writestr(info, source.read_bytes(), compress_type=ZIP_DEFLATED)


def release(revision, destination):
    rev = subprocess.check_output(["git", "rev-parse", "--verify", "--end-of-options", revision + "^{commit}"],
                                  cwd=ROOT, text=True).strip()
    epoch = int(subprocess.check_output(["git", "show", "-s", "--format=%ct", rev], cwd=ROOT))
    env = dict(os.environ, SOURCE_DATE_EPOCH=str(epoch), PIP_NO_INDEX="1", PYTHONHASHSEED="0", TZ="UTC")
    destination = destination.resolve()
    if destination.exists():
        raise ValueError(f"release output already exists: {destination}")
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=destination.parent, prefix=".xplat-release-") as temp:
        work = Path(temp)
        src, assets, evidence = work / "checkout", work / "assets", work / "proof"
        assets.mkdir()
        evidence.mkdir()
        run(["git", "clone", "-q", "--no-local", "--no-checkout", ROOT, src], work, env)
        run(["git", "checkout", "-q", "--detach", rev], src, env)
        run([sys.executable, "-m", "build", "--no-isolation", "--sdist", "--outdir", assets], src, env)
        sdist, = assets.glob("*.tar.gz")
        normalize_sdist(sdist, epoch)
        run([sys.executable, "-m", "pip", "wheel", "--no-deps", "--no-build-isolation", "--no-index",
             "--no-cache-dir", "--wheel-dir", assets, sdist], work, env)
        wheel, = assets.glob("*.whl")
        venv = work / "venv"
        run([sys.executable, "-m", "venv", "--without-pip", venv], work, env)
        run([sys.executable, "-m", "pip", "--python", venv / "bin/python", "install", "--no-index",
             "--no-deps", wheel], work, env)
        consumer_env = {k: v for k, v in env.items() if k not in {"XPLAT_ROOT", "PYTHONPATH"}}
        cli, product, product_out = venv / "bin/xplat", work / "robot-lab/product.json", work / "robot-out"
        run([cli, "init", product.parent, "--template", "robot"], work, consumer_env)
        for operation in ("configure", "build", "test", "package"):
            args = [cli, operation, "--product", product, "--out-dir", product_out]
            if operation != "configure":
                args.append("--locked")
            run(args, work, consumer_env)
        product_asset = assets / f"robot-lab-{VERSION}.zip"
        shutil.copyfile(product_out / product_asset.name, product_asset)
        shipped = work / "delivered-product.json"
        with ZipFile(product_asset) as package:
            shipped.write_bytes(package.read("product.json"))
        run([cli, "verify", "--product", shipped, "--archive", product_asset, "--sha256",
             sha256(product_asset.read_bytes()).hexdigest()], work, consumer_env)
        run([sys.executable, "tools/v03_matrix.py", "--out", evidence / "matrix", "--with-ch32"], src, env)
        run([sys.executable, "tools/v03_coverage.py", "--output", evidence / "core-coverage.json"], src, env)
        for path in ("evidence/v03-native/models.json", "evidence/v03-ecosystem/consumer.json",
                     "evidence/v0.3/xp032/record.json", "docs/v0.3/acceptance.md"):
            target = evidence / path
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src / path, target)
        shutil.copytree(src / "licenses", evidence / "licenses")
        (evidence / "revision.json").write_text(json.dumps({"revision": rev, "version": VERSION,
            "physical_runs": 0, "scope": "software engineering release"}, indent=2) + "\n")
        archive_evidence(evidence, assets / f"xplat-v{VERSION}-verification.zip")
        run([sys.executable, "tools/v03_sbom.py", "--revision", rev, "--assets", assets,
             "--output", assets / f"xplat-v{VERSION}.spdx.json"], src, env)
        sums = "".join(f"{sha256(p.read_bytes()).hexdigest()}  {p.name}\n" for p in sorted(assets.iterdir()))
        (assets / "SHA256SUMS").write_text(sums)
        assets.rename(destination)
        print(f"Release {VERSION} at {rev} written to {destination}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--revision", default="HEAD")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    try:
        release(args.revision, args.out)
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        sys.exit(f"Release failed: {error}")
