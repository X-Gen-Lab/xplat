"""Execute the examples in the *installed wheel* and check concrete hardware-model observations."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile
import venv

VECTORS = "884654434060591c28248e819857b27318f1ee251bbcfc064db74be316624aec"
# Target, example within SDK, CLI profile, tested payload, expected evidence level.
FIRMWARE = [
    ("host", "communication", "host", "app.elf", "host"),
    ("avr", "communication", "tiny", "app.hex", "model"),
    ("g474-bare", "hardware/dual-uart", "standard", "app.bin", "model"),
    ("g474-freertos", "communication", "standard", "app.bin", "model"),
    ("at89s52", "8051", "nano", "app.ihx", "model"),
    ("ch32v203", "riscv", "tiny", "app.bin", "model"),
]
NATIVE = {
    "zephyr": ("zephyr-native", "native/zephyr", "standard", "app.elf", "model"),
    "esp-idf": ("esp32s3-idf", "native/esp32s3", "standard", "app.bin", "model"),
}


def require(condition, detail):
    if not condition:
        raise ValueError(detail)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read(path):
    return json.loads(path.read_bytes())


def observations(target, data):
    if target == "host":
        rows = {line["case"]: line["echo"] for line in data["observations"]}
        return data["vectors_sha256"] == VECTORS and rows["bad-abc-crc"] == rows["stale-prefix"] == "" and (
            rows["after-timeout"] == rows["abc"] == "7e0361626382ca7e")
    if target == "avr":
        return ("echo recovered" in data["activity_result"] and "continuous_session PASS" in data["vector_results"]
                and any(VECTORS in line for line in data["vector_results"]))
    if target == "g474-bare":
        return data["uart1"] == {"divisor": 278, "octet": 77} and data["uart2"] == {"divisor": 139, "octet": 68}
    if target == "g474-freertos":
        lines = data["vector_results"]
        return (any(VECTORS in line for line in lines) and any("PASS after-timeout: echo=[7e 03 61" in line for line in lines)
                and any("PASS FreeRTOS IRQ/notification" in line for line in lines))
    if target == "at89s52":
        rows = {row["id"]: row["observations"] for row in data["cases"]}
        checksums = {name: (rows[name]["xp_vector_high"] << 8) | rows[name]["xp_vector_low"]
                     for name in ["standard", "empty", "binary"]}
        return (checksums == {"standard": 0x29B1, "empty": 0xFFFF, "binary": 0x0EEF}
                and rows["bad-check"]["xp_test_status"] == 0x5A and rows["length-exceeded"]["xp_test_status"] == 0xE1)
    if target == "ch32v203":
        return (data["scope"] == "RV32IMAC CPU and memory" and data["symbols"] ==
                {"xplat_example_complete": 1, "xplat_example_crc": 58291})
    if target == "zephyr-native":
        return data["exit_code"] == 0 and data["observed"] == "XPlat native received abc"
    if target == "esp32s3-idf":
        return data["exit_code"] == 0 and data["model"] == "esp32s3" and data["vector_sha256"] == VECTORS
    raise ValueError(f"missing acceptance observations for {target}")


def run(wheel, suite, out, bundle=None):
    require(not out.exists(), f"output directory already exists: {out}")
    out.mkdir(parents=True)
    env = dict(os.environ, PYTHONNOUSERSITE="1", PIP_DISABLE_PIP_VERSION_CHECK="1")
    for key in ["PYTHONPATH", "XPLAT_ROOT"]:
        env.pop(key, None)
    with tempfile.TemporaryDirectory(prefix="installed-xplat-") as workspace:
        tmp = Path(workspace)
        environment = tmp / "env"
        venv.EnvBuilder(with_pip=False).create(environment)
        python = environment / "bin/python"
        subprocess.run([sys.executable, "-m", "pip", "--python", python, "install", "--no-index", "--no-deps", wheel],
                       cwd=tmp, env=env, check=True)
        # Locate files through installation metadata. Importing a checkout here would mask a missing SDK resource.
        files = subprocess.check_output([python, "-I", "-c",
            "from importlib.metadata import distribution; d=distribution('xplat-engine'); "
            "print(d.locate_file(next(p for p in d.files if str(p).endswith('/examples/communication/project.json'))))"],
            cwd=tmp, text=True, env=env)
        examples = Path(files.strip()).parents[1]
        if bundle:
            # Make a silent fallback to the wheel's platform data impossible.
            root = examples.parent.resolve()
            require(root.name == "_platform" and root.is_relative_to(environment), "unexpected installed data root")
            root.rename(tmp / "unused")
            with tarfile.open(bundle, "r:gz") as archive:
                require(all(m.isfile() for m in archive), "bundle contains a non-file")
                archive.extractall(tmp / "unpacked", filter="data")
            data, = (tmp / "unpacked").iterdir()
            relocated = data.rename(tmp / "separate data")
            examples = relocated / "examples"
            env["XPLAT_ROOT"] = str(relocated)
        results = {}
        for target, example, profile, payload, level in FIRMWARE if suite == "firmware" else [NATIVE[suite]]:
            consumer = shutil.copytree(examples / example, tmp / target)
            dest = out / target
            verb = "test" if level == "host" else "simulate"
            args = ["--project", consumer / "project.json", "--target", target, "--profile", profile, "--out-dir", dest]
            for command in ["configure", verb]:
                trailing = ["--locked"] if command == verb else []
                subprocess.run([environment / "bin/xplat", command, *args, *trailing], cwd=consumer,
                               env=env, check=True)
            subprocess.run([environment / "bin/xplat", "verify", "--require-test", "--project",
                            consumer / "project.json", "--target", target, "--out-dir", dest],
                           cwd=consumer, env=env, check=True)
            current = dest / "current"
            data = read(current / "test-result.json")
            require(data["level"] == level and observations(target, data), f"{target}: unexpected observation {data}")
            manifest = read(current / "manifest.json")["files"]
            require(all(digest(current / name) == sha for name, sha in manifest.items()), f"{target}: invalid inventory")
            results[target] = {"level": level, "payload_sha256": digest(current / payload),
                               "observations_sha256": digest(current / "test-result.json")}
    result = {"wheel_sha256": digest(wheel), "targets": results, "physical_runs": 0}
    if bundle:
        result["platform_sha256"] = digest(bundle)
    (out / "observations.json").write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wheel", required=True, type=Path)
    parser.add_argument("--suite", choices=["firmware", *NATIVE], required=True)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--bundle", type=Path, help="remove installed data and execute a relocated Platform Bundle")
    args = parser.parse_args()
    print(json.dumps(run(args.wheel.resolve(), args.suite, args.out.resolve(), args.bundle), indent=2))
