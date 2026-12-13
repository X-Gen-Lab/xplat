#!/usr/bin/env python3
"""Run six detached firmware/Host consumers and development-only UFI round trips."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from zipfile import ZipFile


ROOT = Path(__file__).resolve().parents[3]
CLI = [sys.executable, ROOT / "xplat.py"]


def digest(data):
    return hashlib.sha256(data).hexdigest()


def update_trial(archive, vendor, destination):
    """Exercise the locked upstream UFI1 tool on actual packaged payloads. No production identity."""
    destination.mkdir()
    verifier = vendor / "universalboot.image"
    locked = json.loads((ROOT / "platform/dependencies/upstream.lock.json").read_bytes())
    for name, item in locked["packages"]["universalboot.image"]["files"].items():
        if digest((verifier / name).read_bytes()) != item["sha256"]:
            raise ValueError(f"unexpected image tool input: {name}")
    tool = [sys.executable, "-I", verifier / "uff_image.py"]
    public = destination / "test-public.sec1"
    reports = {}
    with tempfile.TemporaryDirectory() as work:
        private = Path(work) / "temporary.pem"
        subprocess.run([*tool, "keygen", "--private", private, "--public", public], check=True)
        for node, component in (("left", 3), ("right", 4)):
            source = "images/" + node + "-app/"
            raw = archive.read(source + "app.bin")
            plan = json.loads(archive.read(source + "build-ir.json"))
            layout = plan["build"]["layout"]
            header = layout["partitions"]["app"]["reserved_prefix"]
            payload = Path(work) / (node + ".bin")
            payload.write_bytes(raw)
            image = destination / (node + ".ufi")
            subprocess.run([*tool, "pack", "--input", payload, "--output", image, "--private", private,
                            "--vendor", "1", "--product", "7", "--component", str(component), "--key-id", "1",
                            "--version", "0.7.0", "--counter", "1", "--link-address", hex(layout["origin"]),
                            "--envelope-size", str(header), "--hw-min", "1", "--hw-max", "1"], check=True)
            signed = image.read_bytes()
            if signed[header:] != raw or len(signed) > layout["partitions"]["staging"]["size"]:
                raise ValueError("UFI1 payload or storage mismatch")
            receipt = destination / (node + ".json")
            subprocess.run([sys.executable, ROOT / "engineering/scripts/ecosystem.py", "verify-image",
                            "--vendor", vendor, "--image", image, "--public", public, "--out", receipt], check=True)
            record = json.loads(receipt.read_bytes())
            details = record["manifest"]
            if (details["payload_digest"] != digest(raw) or details["link_address"] != layout["origin"]
                    or details["component_id"] != component or not record["authenticated"]):
                raise ValueError("different image identity after UFI1 verification")
            damaged = Path(work) / "damaged.ufi"
            damaged.write_bytes(signed[:-1] + bytes([signed[-1] ^ 1]))
            result = subprocess.run([*tool, "verify", "--public", public, "--input", damaged],
                                    capture_output=True, text=True)
            if not result.returncode or "payload digest mismatch" not in result.stderr:
                raise ValueError("modified upgrade did not trigger a digest error")
            reports[node] = dict(record, damaged_payload="rejected")
    return reports


def joint_trial(project):
    """Run the four firmware workers with separate static storage and a simulated device bus."""
    device = ROOT / "tests/device/cube"
    platform = ROOT / "platform"
    nexus = project / "vendor/nexus.algorithms.crc"
    xlink = project / "vendor/xlink.compact"
    includes = [project, project / "protocol", project / "endpoint", project / "gateway/bridge",
                nexus / "include", xlink / "include", platform / "components/adapters/link-v1/include",
                platform / "components/foundation.crc16/include", platform / "components/foundation.fsm/include",
                platform / "providers/service/xlink-velocity/include", platform / "providers/device/g4-motor/include"]
    includes.extend(platform / "contracts" / p for p in
                    ("device/motor", "device/output", "device/staging", "device/serial", "execution/periodic", "service/crc16"))
    sources = [nexus / "src/crc.c", xlink / "src/codec/compact/sample.c",
               platform / "components/adapters/link-v1/src/xplat_link.c",
               platform / "providers/service/checksum/nexus-crc/src/crc16.c",
               platform / "providers/service/xlink-velocity/src/velocity.c",
               platform / "providers/device/g4-motor/src/loop.c",
               project / "protocol/drive.c", project / "gateway/bridge/bridge.c"]
    cc = ["gcc", "-std=c99", "-Wall", "-Wextra", "-Werror", "-pedantic", *["-I" + str(p) for p in includes]]
    with tempfile.TemporaryDirectory() as work:
        for node in ("power", "chassis", "left", "right"):
            axis = node in ("left", "right")
            entry = f"motor/{node}.c" if axis else f"{node}/main.c"
            obj = Path(work) / (node + ".o")
            options = ["-DAXIS"] if axis else []
            subprocess.run([*cc, f"-DIMAGE={node}", f'-DENTRY="{entry}"', *options,
                            "-c", device / "robot_node.c", "-o", obj], check=True)
            sources.append(obj)
        image = Path(work) / "joint"
        subprocess.run([*cc, device / "robot_joint.c", *sources, "-o", image], check=True)
        run = subprocess.run([image], check=True, timeout=10, text=True, stdout=subprocess.PIPE)
    return dict(level="host-sil", replaced=["scheduler", "UART", "registers"], observations=run.stdout.splitlines())


def replay(registry, out):
    if out.is_relative_to(ROOT):
        raise ValueError("use a fresh destination outside the repository")
    out.mkdir(parents=True, exist_ok=False)
    project = out / "consumer"
    shutil.copytree(ROOT / "products/stm32-robot-controller", project)
    vendor = project / "vendor"
    subprocess.run([*CLI, "registry", "restore", "--registry", registry, "--lock",
                    ROOT / "examples/ecosystem/components.lock", "--dest", vendor], check=True, cwd=project)
    joint = joint_trial(project)
    build = out / "build"
    args = ["--product", project / "product.json", "--out-dir", build]
    for command in ("configure", "test", "package"):
        options = [] if command == "configure" else ["--locked"]
        subprocess.run([*CLI, command, *args, *options], check=True, cwd=project)
    archive = build / "stm32-robot-controller-0.7.0.zip"
    subprocess.run([*CLI, "verify", *args, "--archive", archive], check=True, cwd=project)
    with ZipFile(archive) as package:
        images = {}
        for row in json.loads(package.read("product.json"))["images"]:
            start = "images/" + row["id"] + "/"
            result = json.loads(package.read(start + "test-result.json"))
            if result.get("passed", True) is not True or result.get("exit_code", 0) != 0 or result["level"] != ("host" if row["node"] == "linux" else "model"):
                raise ValueError(f"wrong execution scope for {row['id']}")
            images[row["node"]] = dict(target=row["target"], result=result,
                                       elf=digest(package.read(start + "app.elf")))
        if len(images) != 6 or images["left"]["elf"] == images["right"]["elf"]:
            raise ValueError("incomplete fleet or duplicate controller identity")
        trials = update_trial(package, vendor, out / "development-update")
    summary = dict(archive=digest(archive.read_bytes()), images=images, development_update=trials, joint=joint,
                   public_distribution="BLOCKED", physical_hardware="NOT_EVALUATED")
    (out / "report.json").write_text(json.dumps(summary, indent=2) + "\n")
    print(summary["archive"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--registry", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    replay(args.registry.resolve(), args.out.resolve())
