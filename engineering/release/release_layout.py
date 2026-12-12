"""Names and contents of source-controlled software release assets."""
from dataclasses import dataclass
from functools import lru_cache
import gzip
import io
import json
from pathlib import Path, PurePosixPath
import re
import subprocess
import sys
import tarfile

CHECKOUT = Path(__file__).resolve().parents[2]
PACKAGING_LOCK = "engineering/ci/ci/release-python.txt"
if not __package__:
    sys.path[:0] = [str(CHECKOUT), str(CHECKOUT / "host/src")]

from xplat_engine.verification.receipts import validate_report


def packaging_versions(raw):
    """Read the package versions from a locked requirements file."""
    return dict(line.split()[0].split("==", 1) for line in raw.decode().splitlines()
                if line.strip() and not line.startswith("#"))


@dataclass(frozen=True)
class Layout:
    version: str
    product_id: str
    product_version: str

    @classmethod
    def read(cls, blob):
        try:
            raw = blob("products/robot-lab/product.json")
        except (OSError, KeyError, ValueError):
            raw = blob("examples/robot/product.json")
        manifest = json.loads(raw)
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
    def platform(self):
        return f"xplat-platform-{self.version}.tar.gz"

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
        return (self.wheel, self.sdist, self.sdk, self.platform, self.product, self.proof,
                "support-matrix.json", "qualification.json", "release-notes.md")

    @property
    def published(self):
        return {*self.assets, self.spdx, "SHA256SUMS"}


class Source:
    def __init__(self, revision):
        self.commit = self.git("rev-parse", "--verify", "--end-of-options", revision + "^{commit}").decode().strip()
        self.location = f"git+https://github.com/X-Gen-Lab/xplat.git@{self.commit}"
        self.epoch = int(self.git("show", "-s", "--format=%ct", self.commit))
        self.layout = Layout.read(self.blob)

    @staticmethod
    def git(*args):
        return subprocess.check_output(["git", "-C", CHECKOUT, *args], stderr=subprocess.PIPE)

    @lru_cache(maxsize=None)
    def blob(self, name):
        if not check_path(name):
            raise ValueError("invalid source path: " + name)
        try:
            return self.git("show", self.commit + ":" + name)
        except subprocess.CalledProcessError as error:
            raise ValueError(f"missing source at {self.commit}: {name}") from error


def platform_sources(blob):
    """Project the reviewed installed data closure without Python implementation files."""
    inventory = blob("host/packaging/files.txt").decode().splitlines()
    if not inventory or inventory != sorted(set(inventory)):
        raise ValueError("invalid platform distribution inventory")
    files = {"VERSION": "VERSION"}
    for name in inventory:
        if not name.startswith("host/src/xplat_engine/"):
            files[name] = name
    return files


def sdk_sources(blob):
    """Map each SDK archive member to its authoritative source at the same revision."""
    try:
        authorities = blob("host/packaging/files.txt").decode().splitlines()
    except (OSError, KeyError, ValueError):
        sources = blob("distribution/files.txt").decode().splitlines()
        names = {n for n in sources if n.startswith(("sdk/", "contracts/", "components/stream-transfer/"))}
        return {name: name for name in sorted(names | {"VERSION", "distribution/sdk-README.md"})}

    modules = ("platform/contracts/", "platform/components/stream-transfer/")
    members = {
        path.removeprefix("platform/"): path for path in authorities if path.startswith(modules)
    }
    # The CLI may omit device test sources and native Makefiles. Select
    # everything the archive's own build requires from the same Git revision.
    for name in ("Makefile", "component.json", "src/xp_transfer.c", "include/xp_transfer.h",
                 "tests/test_transfer.c"):
        path = "components/stream-transfer/" + name
        members[path] = "platform/" + path
    members.update({
        "VERSION": "VERSION",
        "distribution/sdk-README.md": "host/packaging/sdk-README.md",
        "sdk/Makefile": "host/packaging/c-sdk/Makefile",
        "docs/specifications/link-v1.md": "docs/specifications/link-v1.md",
        "docs/guides/foundation-components.md": "docs/guides/foundation-components.md",
        "sdk/examples/host_demo.c": "examples/getting-started/link-v1/host_demo.c",
        "sdk/include/xplat_link.h": "platform/components/adapters/link-v1/include/xplat_link.h",
        "sdk/src/xplat_link.c": "platform/components/adapters/link-v1/src/xplat_link.c",
        "providers/bsp/mcs51-rom/provider.json": "platform/providers/bsp/mcs51-rom/provider.json",
        "providers/bsp/mcs51-rom/include/xp_mcs51_rom.h": "platform/providers/bsp/mcs51-rom/include/xp_mcs51_rom.h",
        "sdk/tests/link_contracts.c": "platform/components/adapters/link-v1/tests/link_contracts.c",
    })
    for component in ("codec", "crc16", "fsm", "logger", "ringbuffer"):
        module = f"platform/components/foundation.{component}"
        header = f"xplat_{component}.h"
        members[f"sdk/include/{header}"] = f"{module}/include/{header}"
        test = f"{component}_test.c"
        members[f"sdk/tests/{test}"] = f"{module}/tests/{test}"
    return dict(sorted(members.items()))


def build_sdk(blob, sources, root, epoch):
    if not check_path(root) or "/" in root:
        raise ValueError(f"invalid C SDK archive root: {root}")
    buffer = io.BytesIO()
    with gzip.GzipFile(filename="", mode="wb", fileobj=buffer, mtime=epoch) as stream:
        with tarfile.open(fileobj=stream, mode="w", format=tarfile.USTAR_FORMAT) as tar:
            for name, source in sorted(sources.items()):
                if not check_path(name) or not check_path(source):
                    raise ValueError(f"invalid C SDK archive path: {name} from {source}")
                data = blob(source)
                info = tarfile.TarInfo(f"{root}/{name}")
                info.size, info.mode, info.mtime = len(data), 0o644, epoch
                tar.addfile(info, io.BytesIO(data))
    return buffer.getvalue()


def check_path(name):
    path = PurePosixPath(name)
    return (path.parts and not path.is_absolute() and path.as_posix() == name
            and ".." not in path.parts and "\\" not in name and ":" not in name)


def unpack_sdk(data, root):
    files = {}
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tar:
        for member in tar:
            name = member.name.removeprefix(root + "/")
            if (member.name == name or not member.isfile() or member.type != tarfile.REGTYPE
                    or not check_path(name) or name in files):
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
            validate_report(obs, require_status=True, plan=plan, tools=tools)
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
