"""Run selected real, software-only product checks with a new output tree."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
from zipfile import ZipFile

from model_support import check

HERE = Path(__file__).resolve().parent
PRODUCT = HERE.parent
ROOT = HERE.parents[2]
SUITES = ("host", "models", "network", "openeth", "ecosystem", "services")


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def checkout():
    def git(*args):
        return subprocess.check_output(["git", "-C", ROOT, *args], text=True).strip()

    check(Path(git("rev-parse", "--show-toplevel")).resolve() == ROOT, "expected the XPlat checkout root")
    check(not git("status", "--porcelain=v1", "--untracked-files=all"),
          "use a clean checkout for acceptance and a separate output directory")
    commit = git("rev-parse", "HEAD")
    return {"commit": commit, "tree": git("rev-parse", commit + "^{tree}")}


def inputs():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--suite", action="append", choices=("all", *SUITES), help="repeatable, default all")
    parser.add_argument("--work", type=Path, required=True, help="new directory outside this product")
    parser.add_argument("--archive", type=Path, help="trusted six-member ZIP")
    parser.add_argument("--sha256", help="trusted digest from the producer")
    parser.add_argument("--s3", type=Path, help="gateway S3 current directory for exactly that firmware")
    parser.add_argument("--rom", type=Path, help="S3 ROM from the selected Espressif QEMU")
    parser.add_argument("--qemu", default="qemu-system-xtensa")
    parser.add_argument("--mqtt-python", type=Path, help="Python with amqtt==0.11.3 and paho-mqtt==2.1.0")
    parser.add_argument("--registry", type=Path, help="local registry with the locked Nexus, XLink and Tools")
    parser.add_argument("--native", type=Path, help="Universal Boot native file model")
    parser.add_argument("--boot-bin", type=Path, help="directory containing the pinned uff-update and uff-image")
    args = parser.parse_args()
    args.suite = set(SUITES if not args.suite or "all" in args.suite else args.suite)
    for key, fields in (("models", ("archive", "sha256", "s3", "rom")), ("network", ("rom",)),
                        ("openeth", ("rom", "mqtt_python")), ("ecosystem", ("registry", "native", "boot_bin"))):
        if key in args.suite:
            for field in fields:
                if not getattr(args, field):
                    parser.error(f"{key} requires --{field.replace('_', '-')}")
    if args.suite & {"models", "network", "openeth"}:
        args.qemu = shutil.which(args.qemu)
        if not args.qemu:
            parser.error("Espressif Xtensa QEMU missing from PATH")
    if args.suite & {"models", "openeth"}:
        for variable in ("IDF_PATH", "IDF_PYTHON_ENV_PATH"):
            if not os.environ.get(variable):
                parser.error(f"activate the IDF environment to provide {variable}")
    for name, value in vars(args).items():
        if isinstance(value, Path):
            # Preserve venv executable paths even when bin/python is a symbolic link.
            setattr(args, name, value.absolute())
    if args.work.resolve().is_relative_to(PRODUCT):
        parser.error("output under the product would recursively copy itself")
    return args


def main():
    args = inputs()
    work, suites = args.work, args.suite
    revision = checkout()
    work.mkdir(parents=True, exist_ok=False)
    logs = work / "logs"
    logs.mkdir()
    evidence = {**revision, "suites": sorted(suites), "checks": [], "complete": False}
    cli = [sys.executable, ROOT / "xplat.py"]
    environment = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", PYTHONPATH=str(ROOT / "host/src"),
                       XPLAT_ROOT=str(ROOT))

    def save():
        (work / "acceptance.json").write_text(json.dumps(evidence, indent=2, sort_keys=True) + "\n")

    def run(label, *command, path=None):
        env = dict(environment)
        if path:
            env["PATH"] = str(path) + os.pathsep + env["PATH"]
        start = time.monotonic()
        print("Running", label, flush=True)
        log = logs / (label + ".log")
        with log.open("wb") as stream:
            process = subprocess.run(command, cwd=ROOT, env=env, stdout=stream, stderr=subprocess.STDOUT)
        entry = {"name": label, "exit": process.returncode, "seconds": round(time.monotonic() - start, 2),
                 "log": str(log.relative_to(work)), "sha256": digest(log)}
        evidence["checks"].append(entry)
        save()
        check(process.returncode == 0, f"{label} failed, see {log}\n{log.read_text(errors='replace')[-1500:]}")

    save()
    if "host" in suites:
        run("host-tests", sys.executable, "-m", "unittest", "-v", "tests.device.test_robot_gateway",
            "tests.device.test_connectivity", "tests.device.test_esp_services", "tests.system.test_esp_robot_gateway")

    if suites & {"host", "ecosystem"}:
        descriptor = PRODUCT / "host-system.json"
        for step in ("configure", "test", "package"):
            flags = [] if step == "configure" else ["--locked"]
            run("linux-" + step, *cli, step, "--product", descriptor, "--out-dir", work / "host", *flags)
        archive = work / "host/robot-host-system-0.6.0.zip"
        evidence["linux_sha256"] = digest(archive)
        run("linux-independent", *cli, "verify", "--product", descriptor, "--archive", archive,
            "--sha256", evidence["linux_sha256"])

    if "ecosystem" in suites:
        run("restored-consumer", sys.executable, ROOT / "engineering/scripts/replay_ecosystem.py",
            "--registry", args.registry)
        run("compact", sys.executable, HERE / "compact.py", "--registry", args.registry,
            "--lock", ROOT / "examples/ecosystem/components.lock", "--cli", *cli)
        run("boot-model", sys.executable, HERE / "boot_host.py", "--native", args.native,
            "--archive", archive, "--sha256", evidence["linux_sha256"], "--cli", *cli, path=args.boot_bin)

    if suites & {"models", "network", "openeth"}:
        model = ("--qemu", args.qemu, "--rom", args.rom)
    if suites & {"models", "openeth"}:
        idf_bin = Path(os.environ["IDF_PYTHON_ENV_PATH"]) / "bin"
    if "models" in suites:
        check(digest(args.archive) == args.sha256, "unexpected six-member ZIP digest")
        with ZipFile(args.archive) as product:
            files = json.loads(product.read("inventory.json"))["images"]["gateway-app"]
            paths = list(args.s3.iterdir())
            check(all(p.is_file() and not p.is_symlink() for p in paths), "unexpected S3 directory entry")
            actual = {path.name: digest(path) for path in paths}
            check("app.bin" in files and files == actual, "S3 evidence and product inventories differ")
        evidence["product_sha256"] = args.sha256
        evidence["s3_bin_sha256"] = files["app.bin"]
        run("joint", sys.executable, HERE / "joint.py", "--archive", args.archive, "--sha256", args.sha256, *model)
        run("peer", *cli, "test", "--project", PRODUCT / "peer.json", "--out-dir", work / "peer")
        run("uart", sys.executable, HERE / "uart.py", "--evidence", args.s3, "--peer", work / "peer/current", *model)
        generator = Path(os.environ["IDF_PATH"]) / "components/nvs_flash/nvs_partition_generator/nvs_partition_gen.py"
        for test in ("nvs", "ota"):
            run(test, idf_bin / "python", HERE / (test + ".py"), "--evidence", args.s3,
                "--generator", generator, *model)

    if "network" in suites:
        run("network", *cli, "test", "--project", HERE / "network.json", "--out-dir", work / "network")
        run("network-soak", sys.executable, HERE / "network_soak.py", "--evidence", work / "network/current", *model)

    if "openeth" in suites:
        run("openeth", args.mqtt_python, HERE / "openeth/openeth.py", "--root", ROOT, *model, path=idf_bin)

    if "services" in suites:
        for name, target in (("provision", "esp32s3-idf55"), ("ethernet", "esp32p4-idf"),
                             ("thread", "esp32c5-idf"), ("thread", "esp32c6-idf"), ("thread", "esp32h2-idf")):
            label = name + "-" + target
            run(label, *cli, "test" if name == "provision" else "build", "--project", PRODUCT / (name + ".json"),
                "--target", target, "--out-dir", work / label)
            run(label + "-verify", *cli, "verify", "--out-dir", work / label)
    check(checkout() == revision, "acceptance checkout changed while checks were running")
    evidence["complete"] = True
    save()
    print("Gateway acceptance complete", work / "acceptance.json")


if __name__ == "__main__":
    main()
