"""Names and contents of source-controlled software release assets."""
from dataclasses import dataclass
import gzip
import io
import json
from pathlib import PurePosixPath
import re
import tarfile

import sys
from pathlib import Path
if not __package__:
    checkout = Path(__file__).resolve().parents[2]
    sys.path[:0] = [str(checkout), str(checkout / "host/src")]

from xplat_engine.executors import validate_report


@dataclass(frozen=True)
class Layout:
    version: str
    product_id: str
    product_version: str

    @classmethod
    def read(cls, blob):
        manifest = json.loads(blob("products/robot-lab/product.json"))
        version = blob("VERSION").decode("ascii").strip()
        for value in (version, manifest["version"]):
            if not re.fullmatch(r"(0|[1-9][0-9]*)(\.(0|[1-9][0-9]*)){2}", value):
                raise ValueError(f"invalid release version: {value!r}")
        if not re.fullmatch(r"[a-z][a-z0-9-]*", manifest["id"]):
            raise ValueError("invalid product ID")
        return cls(version, manifest["id"], manifest["version"])

    @property
    def dist(self):
        return "xplat_engine-" + self.version

    @property
    def wheel(self):
        return self.dist + "-py3-none-any.whl"

    @property
    def sdist(self):
        return self.dist + ".tar.gz"

    @property
    def sdk(self):
        return f"xplat-sdk-{self.version}.tar.gz"

    @property
    def product(self):
        return f"{self.product_id}-{self.product_version}.zip"

    @property
    def proof(self):
        return f"xplat-v{self.version}-verification.zip"

    @property
    def spdx(self):
        return f"xplat-v{self.version}.spdx.json"

    @property
    def notes(self):
        return f"docs/releases/{self.version}.md"

    @property
    def assets(self):
        return (self.wheel, self.sdist, self.sdk, self.product, self.proof,
                "support-matrix.json", "qualification.json", "release-notes.md")

    @property
    def published(self):
        return {*self.assets, self.spdx, "SHA256SUMS"}


def sdk_members(blob):
    """Use the reviewed Python distribution inventory for sources shared by both products."""
    sources = blob("host/packaging/files.txt").decode().splitlines()
    names = {n for n in sources if n.startswith(("sdk/", "platform/contracts/", "platform/components/stream-transfer/"))}
    return sorted(names | {"VERSION", "host/packaging/sdk-README.md"})


def build_sdk(blob, names, root, epoch):
    buffer = io.BytesIO()
    with gzip.GzipFile(filename="", mode="wb", fileobj=buffer, mtime=epoch) as stream:
        with tarfile.open(fileobj=stream, mode="w", format=tarfile.USTAR_FORMAT) as tar:
            for name in names:
                data = blob(name)
                info = tarfile.TarInfo(f"{root}/{name}")
                info.size, info.mode, info.mtime = len(data), 0o644, epoch
                tar.addfile(info, io.BytesIO(data))
    return buffer.getvalue()


def unpack_sdk(data, root):
    files = {}
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tar:
        for member in tar:
            name = member.name.removeprefix(root + "/")
            path = PurePosixPath(name)
            if (member.name == name or not member.isfile() or member.type != tarfile.REGTYPE
                    or not path.parts or path.is_absolute() or path.as_posix() != name
                    or ".." in path.parts or "\\" in name or ":" in name or name in files):
                raise ValueError(f"unexpected C SDK archive member: {member.name}")
            files[name] = tar.extractfile(member).read()
    return files


def target_evidence(targets, read):
    reports = {}
    for target in targets:
        def load(name):
            return json.loads(read(f"matrix/{target}/{name}"))
        reports[target] = {"observation": load("test-result.json"), "plan": load("build-ir.json"),
                           "resources": load("resources.json"), "tools": load("platform.lock")["tools"]}
    return reports


def summaries(version, revision, matrix, reports, coverage, sdk, product):
    """Build consumer-facing status exclusively from this candidate's execution receipts."""
    if coverage.get("passed") is not True or not coverage.get("files"):
        raise ValueError("missing passing coverage report")
    targets = []
    for target, row in sorted(matrix["targets"].items()):
        measurement = reports[target]
        obs, plan, tools = measurement["observation"], measurement["plan"], measurement["tools"]
        if version == "0.4.0":
            validate_report(obs)
        else:
            validate_report(obs, require_status=True, plan=plan)
        if row["execution"] != obs["level"] or obs["level"] not in ("host", "model"):
            raise ValueError(f"execution level mismatch for {target}")
        cc = tools.get("gcc", tools.get("cc", {})).get("version", tools.get("version"))
        if not cc:
            raise ValueError(f"missing observed compiler version for {target}")
        resources = {k: v for k, v in measurement["resources"].items() if k.endswith("_bytes") or k == "scope"}
        entry = {"target": target, "board": row["board"], "revision": row["revision"],
                        "image": row["image"], "evidence_level": obs["level"],
                        "support_level": "host-executed" if obs["level"] == "host" else "S2",
                        "executor": obs.get("model", obs.get("executor")),
                        "receipt": f"matrix/{target}/test-result.json",
                        "receipt_sha256": row["artifact_sha256"]["test-result.json"],
                        "abi": {k: v for k, v in plan["abi"].items()
                                if k in {"architecture_id", "core_id", "c_byte_bits", "endianness", "address_spaces"}},
                        "execution_domain": plan["domain"], "profile": plan["profile"],
                        "build_backend": plan["build"]["backend"], "compiler": cc, "resources": resources}
        if "sdk" in tools:
            entry["native_sdk"] = {"framework": plan["build"]["config"]["framework"], "commit": tools["sdk"]["commit"]}
        targets.append(entry)
    matrix_report = {"format": "xplat-support-matrix-v1", "version": version, "source_revision": revision,
                     "targets": targets, "physical_runs": 0, "physical_hil": "BLOCKED", "production": "BLOCKED"}
    qualification = {"format": "xplat-software-qualification-v1", "version": version, "source_revision": revision,
                     "scope": "software", "physical_hil": "BLOCKED", "production": "BLOCKED",
                     "records": {"targets": [t["receipt"] for t in targets], "coverage": "core-coverage.json",
                                 "sdk_consumer": sdk, "product_consumer": product}}
    return matrix_report, qualification
