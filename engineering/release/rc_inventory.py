#!/usr/bin/env python3
"""Generate or verify a deterministic SPDX 2.3 inventory for local engineering artifacts."""
import argparse
from datetime import datetime, timezone
from functools import lru_cache
import hashlib
import io
import json
import os
from pathlib import Path, PurePosixPath
import re
import subprocess
import sys
import tarfile
import tempfile

if not __package__:
    checkout = Path(__file__).resolve().parents[2]
    sys.path[:0] = [str(checkout), str(checkout / "host/src")]

from xplat_engine.model.manifest import unique_keys as keys


ROOT = Path(__file__).resolve().parents[2]


def require(condition, diagnostic):
    if not condition:
        raise ValueError(diagnostic)


REPO_URL = "https://github.com/X-Gen-Lab/xplat"
REPORT = "engineering/records/xp011-integrated"
VARIANTS = {"host-demo", "host-runtime", "avr-demo", "avr-runtime",
            "g474-bare-demo", "g474-freertos-demo", "g474-freertos-runtime"}
KERNEL_COMMIT = "dbf70559b27d39c1fdb68dfb9a32140b6a6777a0"
KERNEL = "platform/dependencies/cache/FreeRTOS-Kernel-V11.1.0.tar.gz"
KERNEL_HASH = "31e570365bc3feb7fbbfa36b93cbc4e2da22f4d02801a1b1513b0f25594f1cea"
UNKNOWN = "NOASSERTION"


def relative(name):
    require(isinstance(name, str) and name and str(PurePosixPath(name)) == name
            and not name.startswith("/") and "\\" not in name and ":" not in name
            and not {"..", "."}.intersection(name.split("/")), "unsafe relative filename")
    return name


def expected(data, digest, label):
    require(hashlib.sha256(data).hexdigest() == digest, label + " digest mismatch")


def json_data(data):
    return json.loads(data, object_pairs_hook=keys)


def identifier(scope, key):
    return "SPDXRef-" + scope + "-" + hashlib.sha256(key.encode()).hexdigest()[:24]


def package(sid, name, version, where=UNKNOWN, declared=UNKNOWN, details=""):
    return {"SPDXID": sid, "name": name, "versionInfo": version, "downloadLocation": where,
            "filesAnalyzed": False, "licenseDeclared": declared, "licenseConcluded": UNKNOWN,
            "copyrightText": UNKNOWN, "sourceInfo": details}


def new_document(repo, commit, assets, extra_manifest, report_dir=REPORT):
    report_dir = relative(report_dir)
    def git(*args):
        return subprocess.check_output(["git", "-C", str(repo), *args], stderr=subprocess.DEVNULL)

    rev = git("rev-parse", "--verify", "--end-of-options", commit + "^{commit}").decode().strip()
    timestamp = int(git("show", "-s", "--format=%ct", rev))
    source_url = f"git+{REPO_URL}.git@{rev}"

    @lru_cache(maxsize=None)
    def blob(path):
        return git("show", rev + ":" + relative(path))

    def payload(name):
        relative(name)
        path = (assets / name).resolve(strict=True)
        require(path.is_relative_to(assets) and path.is_file(), "artifact outside asset root")
        return path.read_bytes()

    source = "SPDXRef-XPlatSources"
    packages = {source: package(source, "XPlat sources", rev, source_url,
                                details="Immutable Git snapshot used to check locked local source digests.")}
    files, relations = {}, set()

    def group(sid, name, version, members, location, notes):
        p = package(sid, name, version, location, details=notes)
        require(sid not in packages, "duplicate package identity")
        sha1s = []
        for path, data in sorted(members.items()):
            fid = identifier("File", path)
            require(fid not in files, "duplicate artifact filename")
            sha1 = hashlib.sha1(data).hexdigest()
            sha1s.append(sha1)
            files[fid] = {"SPDXID": fid, "fileName": "./" + path, "copyrightText": UNKNOWN,
                          "licenseConcluded": UNKNOWN, "licenseInfoInFiles": [UNKNOWN],
                          "checksums": [{"algorithm": "SHA1", "checksumValue": sha1},
                                        {"algorithm": "SHA256", "checksumValue": hashlib.sha256(data).hexdigest()}]}
            relations.add((sid, "CONTAINS", fid))
        p["filesAnalyzed"] = True
        p["licenseInfoFromFiles"] = [UNKNOWN]
        p["packageVerificationCode"] = {"packageVerificationCodeValue":
                                        hashlib.sha1("".join(sorted(sha1s)).encode()).hexdigest()}
        packages[sid] = p
        relations.add(("SPDXRef-DOCUMENT", "DESCRIBES", sid))

    rows = json_data(blob(report_dir + "/replay.json"))
    require(isinstance(rows, list) and len(rows) == len(VARIANTS)
            and {r["variant"] for r in rows} == VARIANTS, "expected seven distinct target configurations")
    kernel = "SPDXRef-FreeRTOS-Kernel"
    for row in rows:
        name = row["variant"]
        lock_name = name + "/target.lock"
        lock_bytes = blob(report_dir + "/" + lock_name)
        expected(lock_bytes, row["lock_sha256"], "committed lock")
        expected(payload(lock_name), row["lock_sha256"], "delivered lock")
        lock = json_data(lock_bytes)
        require(lock["format"] == "xplat-target-lock-v1" and lock["identity"] == row["identity"]
                and lock["identity"]["target"] + "-" + lock["identity"]["variant"] == name
                and lock["artifacts"] == row["artifacts"] and lock["artifacts"], "target or artifact index mismatch")
        members = {lock_name: lock_bytes}
        for filename, digest in lock["artifacts"].items():
            require(relative(filename) == PurePosixPath(filename).name and filename != "target.lock",
                    "invalid locked artifact name")
            path = name + "/" + filename
            members[path] = payload(path)
            expected(members[path], digest, "artifact " + path)
        require({p.name for p in (assets / name).iterdir()} == set(lock["artifacts"]) | {"target.lock"},
                "unexpected files in " + name)
        sid = "SPDXRef-Target-" + name
        group(sid, name, rev, members, UNKNOWN, "Locked build artifacts and their target.lock for " + name)
        relations.add((sid, "GENERATED_FROM", source))
        for path, digest in lock["sources"].items():
            expected(blob(path), digest, "source")
        components = lock["configuration"].get("resolution", {}).get("components", {})
        for component, version in components.items():
            path = "platform/components/" + component + "/component.json"
            require(path in lock["sources"], "resolved component missing from locked sources")
            meta = json_data(blob(path))
            require((meta["id"], meta["version"]) == (component, version), "component identity mismatch")
            cid = identifier("Component", component + "@" + version)
            packages[cid] = package(cid, component, version, source_url,
                                    details=path + " SHA-256 " + lock["sources"][path])
            relations.add((sid, "DEPENDS_ON", cid))
        if KERNEL in lock["sources"]:
            if kernel not in packages:
                archive = blob(KERNEL)
                expected(archive, KERNEL_HASH, "upstream FreeRTOS archive")
                notice = blob("licenses/FreeRTOS-Kernel.txt")
                with tarfile.open(fileobj=io.BytesIO(archive), mode="r:gz") as tar:
                    upstream = tar.extractfile("FreeRTOS-Kernel-" + KERNEL_COMMIT + "/LICENSE.md").read()
                require(upstream == notice, "public FreeRTOS license record mismatch")
                packages[kernel] = package(kernel, "FreeRTOS-Kernel", "V11.1.0",
                    "https://codeload.github.com/FreeRTOS/FreeRTOS-Kernel/tar.gz/" + KERNEL_COMMIT, "MIT",
                    "Upstream commit " + KERNEL_COMMIT + ". Exact LICENSE.md matches licenses/FreeRTOS-Kernel.txt, "
                    "SHA-256 " + hashlib.sha256(notice).hexdigest())
                packages[kernel]["checksums"] = [{"algorithm": "SHA256", "checksumValue": KERNEL_HASH}]
            relations.add((sid, "DEPENDS_ON", kernel))
        if "toolchain/lib/avr/include/avr/io.h" in lock.get("compiler_inputs", {}):
            notice = blob("licenses/avr-libc.txt")
            aid = "SPDXRef-AVR-Libc"
            packages[aid] = package(aid, "avr-libc", UNKNOWN, details=
                "AVR headers and link inputs identified in target.lock. Debian per-file licensing record "
                "licenses/avr-libc.txt SHA-256 " + hashlib.sha256(notice).hexdigest() +
                "; upstream https://github.com/avrdudes/avr-libc. Individual file exceptions apply.")
            relations.add((sid, "DEPENDS_ON", aid))
        for tool, record in lock["tools"].items():
            tool_hash = record["sha256"]
            require(isinstance(tool_hash, str) and re.fullmatch("[0-9a-f]{64}", tool_hash), "invalid tool digest")
            tid = identifier("BuildTool", tool + ":" + tool_hash)
            packages[tid] = package(tid, tool, record.get("version", UNKNOWN),
                                    details="Executable hash from target.lock; external toolchain input.")
            packages[tid]["checksums"] = [{"algorithm": "SHA256", "checksumValue": tool_hash}]
            relations.add((tid, "BUILD_TOOL_OF", sid))

    if extra_manifest:
        extras = json_data(extra_manifest.read_bytes())
        require(isinstance(extras, list), "expected supplemental artifact list")
        for entry in extras:
            require(set(entry) == {"name", "file", "sha256", "source_repository", "source_commit", "source_path"},
                    "invalid supplemental record fields")
            url, ref, srcpath = entry["source_repository"], entry["source_commit"], relative(entry["source_path"])
            require(isinstance(entry["name"], str) and entry["name"].strip(), "empty supplemental name")
            require(isinstance(url, str) and re.fullmatch(r"https://[A-Za-z0-9.-]+/[A-Za-z0-9._/-]+", url),
                    "expected HTTPS source repository URL")
            require(isinstance(ref, str) and re.fullmatch("[0-9a-f]{40}", ref), "expected immutable source commit")
            if url.removesuffix(".git").rstrip("/") == REPO_URL:
                require(git("cat-file", "-t", ref).strip() == b"commit", "expected local source commit")
                git("cat-file", "-e", ref + ":" + srcpath)
            path = relative(entry["file"])
            data = payload(path)
            expected(data, entry["sha256"], "supplemental artifact " + path)
            sid = identifier("Supplement", path)
            group(sid, entry["name"], ref, {path: data}, UNKNOWN, "Source path: " + srcpath)
            origin = identifier("SupplementSource", url + "@" + ref)
            packages[origin] = package(origin, url.rstrip("/").split("/")[-1] + " build source", ref,
                                       "git+" + url.removesuffix(".git") + ".git@" + ref,
                                       details="Pinned origin declared in supplemental inventory.")
            relations.add((sid, "GENERATED_FROM", origin))

    document = {"spdxVersion": "SPDX-2.3", "dataLicense": "CC0-1.0", "SPDXID": "SPDXRef-DOCUMENT",
                "name": "XPlat engineering release inventory",
                "creationInfo": {"creators": ["Tool: XPlat-rc-inventory-1"],
                                 "created": datetime.fromtimestamp(timestamp, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")},
                "packages": [packages[p] for p in sorted(packages)], "files": [files[k] for k in sorted(files)],
                "relationships": [{"spdxElementId": a, "relationshipType": b, "relatedSpdxElement": c}
                                  for a, b, c in sorted(relations)]}
    content = json.dumps(document, sort_keys=True, ensure_ascii=False).encode()
    document["documentNamespace"] = "https://github.com/X-Gen-Lab/xplat/spdx/" + hashlib.sha256(content).hexdigest()
    return (json.dumps(document, sort_keys=True, ensure_ascii=False, indent=2) + "\n").encode()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("generate", "verify"))
    parser.add_argument("--repo", type=Path, default=ROOT)
    parser.add_argument("--commit", default="HEAD")
    parser.add_argument("--assets", type=Path, required=True, help="output directory from replay_targets.py")
    parser.add_argument("--document", type=Path, required=True)
    parser.add_argument("--extra-manifest", type=Path)
    parser.add_argument("--report-dir", default=REPORT, help="replay evidence directory in the selected Git commit")
    args = parser.parse_args()
    try:
        destination = args.document.resolve()
        asset_root = args.assets.resolve()
        require(not any(destination.is_relative_to(asset_root / v) for v in VARIANTS),
                "SBOM destination overlaps locked artifact directory")
        if args.extra_manifest:
            require(destination != args.extra_manifest.resolve() and not any(
                destination == (asset_root / relative(e["file"])).resolve()
                for e in json_data(args.extra_manifest.read_bytes())), "SBOM destination overlaps supplemental input")
        result = new_document(args.repo, args.commit, args.assets.resolve(), args.extra_manifest, args.report_dir)
        if args.mode == "verify":
            require(result == args.document.read_bytes(), "SPDX document mismatch")
        else:
            args.document.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(dir=args.document.parent) as staging:
                pending = Path(staging) / "sbom.json"
                pending.write_bytes(result)
                os.replace(pending, args.document)
        print(args.mode + " OK: SPDX 2.3 SHA-256 " + hashlib.sha256(result).hexdigest())
        return 0
    except (OSError, ValueError, KeyError, TypeError, tarfile.TarError, subprocess.CalledProcessError) as error:
        print("Rejected:", error, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
