"""Observe ESP-IDF applications on the Espressif QEMU CPU and serial models."""
import json
import os
from pathlib import Path
import shutil
import sys

from xplat_engine.infrastructure.files import file_hash, require
from xplat_engine.verification.executors.probes import probe_file
from xplat_engine.verification.fixture import model_access
from xplat_engine.verification.receipts import qemu_outcome
from xplat_engine.verification.process import observer_output, run_observer


# The original dual-core ESP32 model loads separate PRO and APP ROM files.
MODELS = {
    "esp32": ("qemu-system-xtensa", {"rom": "esp32-v3-rom.bin", "app_rom": "esp32-v3-rom-app.bin"}),
    "esp32s3": ("qemu-system-xtensa", {"rom": "esp32s3_rev0_rom.bin"}),
    "esp32c3": ("qemu-system-riscv32", {"rom": "esp32c3-rom.bin"}),
}


def model_tools(machine, env):
    require(machine in MODELS, f"{machine}: no Espressif QEMU model")
    executable, roms = MODELS[machine]
    binary = shutil.which(os.environ.get("XPLAT_ESP_QEMU", executable), path=env["PATH"])
    if not binary:
        return {}
    qemu = Path(binary).absolute()
    directories = observer_output([qemu, "-L", "help"], env=env, text=True, timeout=10).splitlines()
    for directory in directories:
        root = Path(directory.strip())
        if root.is_absolute() and all((root / name).is_file() for name in roms.values()):
            return {"qemu": qemu, **{role: root / name for role, name in roms.items()}}
    return {"qemu": qemu}


def model_identity(machine, env):
    model = model_tools(machine, env)
    identity = {role: file_hash(path) for role, path in model.items()}
    if "qemu" in model:
        version = observer_output([model["qemu"], "--version"], env=env, text=True, timeout=10)
        identity.update(machine=machine, version=version.splitlines()[0])
    return identity


def tool_identity(plan, env):
    return model_identity(plan["build"]["config"]["board"], env)


def run_model(plan, image, env, machine, expected):
    files = plan["test"].get("files", {})
    has_vectors = "vectors" in files
    require(set(files) in ({"probe"}, {"probe", "vectors"}), f"{machine}: unexpected QEMU inputs")
    model_access(plan, peer=("uart.UART1",) if has_vectors else (), observe=("uart.UART0",))
    probe = probe_file(plan, image, "probe", "platform/providers/native/esp-idf/tests/qemu_probe.py")
    model = model_tools(machine, env)
    require("rom" in model, f"{machine}: install Espressif {MODELS[machine][0]} and the matching boot ROMs")
    machines = observer_output([model["qemu"], "-machine", "help"], env=env, text=True, timeout=10)
    require(machine in {row.split()[0] for row in machines.splitlines() if row.split()},
            f"{machine}: selected QEMU cannot run this machine")
    stage = image.parent
    config = (stage / "native-project/sdkconfig").read_text().splitlines()
    require(f'CONFIG_IDF_TARGET="{machine}"' in config, f"{machine}: model differs from the configured SDK")
    require("CONFIG_ESP_CONSOLE_UART_DEFAULT=y" in config and "CONFIG_ESP_CONSOLE_UART_NUM=0" in config,
            f"{machine}: fixture requires the native default UART0 boot console")
    observations = stage / f"{machine}-observations.json"
    command = [sys.executable, "-I", probe, "--machine", machine, "--qemu", model["qemu"],
               "--rom", model["rom"], "--evidence", image, "--observations", observations]
    report = {"level": "model", "model": machine,
              "scope": "QEMU boot, flash and UART only. No RF, pin routing or physical board evidence."}
    if has_vectors:
        vectors = stage / files["vectors"]
        report["vector_sha256"] = file_hash(vectors)
        report["vector_source"] = vectors.read_bytes().decode("utf-8")
        command += ["--vectors", vectors]
    if expected:
        command += ["--expect", expected]
    outcome = stage / f"{machine}-outcome.json"
    command += ["--completion", qemu_outcome(plan["test"])["state"], "--outcome", outcome]
    result = run_observer(command, env=env, text=True, capture_output=True, timeout=90)
    require(not result.returncode, f"{machine}: UART replay failed (exit {result.returncode}): "
            f"{result.stdout[-500:]} {result.stderr[-2400:]}")
    observed = json.loads(observations.read_bytes())
    require(observed and (not expected or observed[0].get("console", "").startswith(expected)),
            f"{machine}: missing business output")
    identity = model_identity(machine, env)
    report.update({key + "_sha256": identity[key] for key in model})
    return dict(report, model_version=identity["version"], observations=observed,
                application=json.loads(outcome.read_bytes()),
                exit_code=result.returncode)


def execute(plan, image, platform_root, env):
    machine = plan["build"]["config"]["board"]
    require(plan["build"]["config"]["framework"] == "esp-idf" and plan["abi"]["soc_id"] == machine,
            "ESP QEMU requires a matching ESP-IDF target and board SoC")
    expected = plan["test"].get("expect")
    require(isinstance(expected, str) and expected.strip() and expected.isprintable(),
            f"{machine}: declare an expected application console line prefix")
    return run_model(plan, image, env, machine, expected)
