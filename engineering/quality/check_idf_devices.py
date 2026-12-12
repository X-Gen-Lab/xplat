#!/usr/bin/env python3
"""Exercise the IDF stations or a signed OTA model from one clean revision."""
import argparse
from hashlib import sha256
import os
from pathlib import Path
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
if not __package__:
    sys.path[:0] = [str(ROOT), str(ROOT / "host/src")]

from engineering.release.release_layout import Source
from engineering.release.release_matrix import digest, document, encoded, image_inventory, require
from xplat_engine.backends.native.environment import native_env
from xplat_engine.backends.native.toolchain import probe
from xplat_engine.infrastructure.toolchain import build_env

STATIONS = {
    "esp-devices": ("esp32s3-idf55", """
        xp_devices_init xp_idf_io_release_all xp_idf_instrument uart_tx_chars uart_read_bytes
        gpio_set_level gpio_get_level i2c_master_transmit_receive spi_device_queue_trans
        ledc_set_duty_and_update adc_oneshot_read gptimer_start mcpwm_capture_timer_start
        pcnt_unit_get_count rmt_transmit twai_new_node_onchip esp_task_wdt_add_user
        esp_pm_lock_acquire esp_partition_get_sha256 esp_reset_reason"""),
    "esp-p4-capture": ("esp32p4-idf", """
        xp_devices_init xp_idf_p4_capture xp_idf_p4_forward_frame i2s_channel_read
        sdmmc_host_init_slot usb_host_install esp_isp_new_processor esp_cam_new_csi_ctlr
        esp_lcd_new_panel_dpi dw_gdma_new_channel"""),
}
OTA = """xp_idf_ota_prepare xp_idf_ota_write xp_idf_ota_verify xp_idf_ota_cancel xp_idf_ota_activate
         esp_ota_begin esp_ota_write esp_ota_end esp_ota_abort esp_ota_set_boot_partition"""


def clean(src):
    require(src.git("rev-parse", "HEAD").decode().strip() == src.commit and
            not src.git("status", "--porcelain"), "expected clean checkout at --revision")


def symbols(run, name, tools, elf, required, env):
    output = run(name + "-nm", [tools["nm"], "--defined-only", elf], env)
    found = {row.split()[-1] for row in output.read_text().splitlines()
             if len(row.split()) >= 3 and row.split()[-2].lower() in ("t", "w")}
    wanted = ["app_main", *required.split()]
    require(set(wanted) <= found, f"{name}: missing ELF definitions {sorted(set(wanted)-found)}")
    return wanted


def native(src, target, env):
    config = document(src.blob(f"platform/targets/{target}.json"))["config"]
    tools, identity = probe({"build": {"config": config, "files": {}}}, env)
    return config, tools, identity


def devices(src, args, run, env):
    cli = [sys.executable, ROOT / "xplat.py"]
    if args.xplat:
        from engineering.quality.check_managed_idf import check_wheel
        cli = [args.xplat.resolve(strict=True)]
        check_wheel(src, cli[0], env, args.out)
    tests = ["tests.device.test_idf_instances", "tests.device.test_idf_faults", "tests.device.test_idf_ota_probe"]
    results = run("contracts", [sys.executable, "-B", "-m", "unittest", "-v", *tests], env, cwd=ROOT)
    lines = results.read_text().splitlines()
    require(lines[-1] == "OK" and not any(" ... skipped" in line for line in lines), "incomplete contract tests")
    rows = {"contracts": {"level": "host", "tests": [line.split()[0] for line in lines if line.endswith(" ... ok")]}}
    require(rows["contracts"]["tests"], "no contract tests executed")
    for name, (target, wanted) in STATIONS.items():
        config, tools, identity = native(src, target, env)
        out = args.out / name
        params = ["--project", ROOT / "examples/native" / name / "project.json", "--target", target, "--out-dir", out]
        run(name + "-configure", [*cli, "configure", *params], env)
        lock = out / "platform.lock"
        before = digest(lock)
        lock.chmod(0o444)
        log = run(name + "-build", [*cli, "build", "--locked", *params], env).read_bytes()
        require(all(s in log for s in (b"Building", b"xplat_native.elf", b"bootloader", f"build {target} OK:".encode())),
                f"{name}: missing cold build evidence")
        verification = run(name + "-verify", [*cli, "verify", *params], env)
        image = out / "current"
        files = image_inventory(image)
        require(before == digest(lock) == files["platform.lock"] and "test-result.json" not in files,
                f"{name}: lock changed or unexpected model evidence")
        locked = document(lock.read_bytes())
        # The native lock can also contain the target's model executor.
        # A station build checks SDK tools and never claims model execution.
        selected = {key: value for key, value in locked["tools"].items() if key != "executor"}
        require(selected == identity and identity["sdk"]["commit"] == config["sdk_commit"],
                f"{name}: tool identity mismatch")
        rows[name] = {"level": "build", "target": target, "files": files, "tools": locked["tools"],
                      "verified": document(verification.read_bytes()),
                      "symbols": symbols(run, name, tools, image / "app.elf", wanted, env)}
        tools["observed"].verify()
    return rows


def ota(src, args, run, env):
    target = "esp32s3-idf55" if args.sdk == "5.5.6" else "esp32s3-idf"
    config, tools, identity = native(src, target, env)
    env = native_env(config, args.out, tools, env)
    project = ROOT / "examples/native/esp32s3-ota"
    directory = args.out / "ota"
    build = directory / "build"
    records = args.out / "records"
    qemu = args.qemu.resolve(strict=True)
    rom = args.rom.resolve(strict=True)
    run("ota-build", [tools["python"], project / "build.py", directory], env)
    manifest = document((directory / "manifest.json").read_bytes())
    facts = document((build / "project_description.json").read_bytes())
    require(manifest["idf"] == "ESP-IDF v" + args.sdk and manifest["sdk_commit"] == identity["sdk"]["commit"]
            and facts["target"] == "esp32s3" and Path(facts["idf_path"]).samefile(tools["sdk"])
            and Path(facts["c_compiler"]).samefile(tools["cc"]), "OTA SDK or compiler differs from selection")
    effective = (build / "sdkconfig").read_text().splitlines()
    require(all(f"CONFIG_{key}=y" in effective for key in (
        "SECURE_SIGNED_ON_UPDATE_NO_SECURE_BOOT", "SECURE_SIGNED_APPS_RSA_SCHEME",
        "BOOTLOADER_APP_ROLLBACK_ENABLE", "FREERTOS_UNICORE", "APP_REPRODUCIBLE_BUILD")),
        "missing effective OTA policy")
    names = symbols(run, "ota", tools, build / "xplat_s3_ota.elf", OTA, env)
    run("ota-model", [tools["python"], project / "check.py", directory, "--qemu", qemu,
                      "--rom", rom, "--records", records], env)
    evidence = document((records / "evidence.json").read_bytes())
    require(evidence["manifest_sha256"] == digest(directory / "manifest.json") and
            evidence["qemu_sha256"] == digest(qemu) and evidence["rom_sha256"] == digest(rom) and
            evidence["check_sha256"] == digest(project / "check.py") and
            all(digest(records / name) == item for name, item in evidence["uart0_sha256"].items()),
            "OTA evidence changed")
    files = {name: digest(build / name) for name in (
        "xplat_s3_ota.elf", "xplat_s3_ota.map", "xplat_s3_ota.bin", "sdkconfig", "config/sdkconfig.h")}
    require(files["xplat_s3_ota.bin"] == manifest["stages"]["base"]["sha256"], "OTA base image changed")
    tools["observed"].verify()
    return {"ota": {"level": "model", "target": target, "manifest": manifest, "evidence": evidence,
                    "files": files, "tools": identity, "symbols": names}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--suite", required=True, choices=("devices", "ota"))
    parser.add_argument("--revision", required=True)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--xplat", type=Path, help="installed wheel CLI for device builds")
    parser.add_argument("--sdk", choices=("5.4.2", "5.5.6"), default="5.5.6")
    parser.add_argument("--qemu", type=Path, help="Espressif qemu-system-xtensa for OTA")
    parser.add_argument("--rom", type=Path, help="matching esp32s3_rev0_rom.bin for OTA")
    parser.add_argument("--jobs", type=int, default=1, help="parallel CMake jobs for OTA")
    args = parser.parse_args()
    if args.suite == "devices" and (args.sdk != "5.5.6" or args.qemu or args.rom):
        parser.error("device stations use ESP-IDF 5.5.6 and do not execute QEMU")
    if args.suite == "ota" and (not args.qemu or not args.rom or args.xplat or args.jobs < 1):
        parser.error("OTA requires --qemu, --rom and positive --jobs, without --xplat")
    src = Source(args.revision)
    clean(src)
    args.out = args.out.resolve()
    require(not args.out.is_relative_to(ROOT) and not args.out.exists(), "choose an unused path outside checkout")
    args.out.mkdir(parents=True)
    for child in ("home", "tmp", "logs"):
        (args.out / child).mkdir()
    env = dict(build_env(), HOME=str(args.out / "home"), TMPDIR=str(args.out / "tmp"), PIP_NO_INDEX="1",
               PYTHONDONTWRITEBYTECODE="1", PYTHONNOUSERSITE="1", GIT_ALLOW_PROTOCOL="",
               CCACHE_DISABLE="1", IDF_COMPONENT_MANAGER="0", CMAKE_BUILD_PARALLEL_LEVEL=str(args.jobs))
    for key in ("XPLAT_NATIVE_PYTHON", "XPLAT_SDK_HOME", "IDF_PATH", "IDF_TOOLS_PATH"):
        if key in os.environ:
            env[key] = str(Path(os.environ[key]).absolute())
    report = {"schema": 1, "suite": args.suite, "sdk": args.sdk, "commit": src.commit,
              "tree": src.git("rev-parse", "HEAD^{tree}").decode().strip(),
              "checkout": sha256(os.fsencode(ROOT)).hexdigest(), "commands": [],
              "scope": "Software only. No physical peripherals, production trust, or power loss tests."}

    def run(name, command, environment, cwd=args.out):
        log = args.out / "logs" / (name + ".log")
        print(name, "->", log, flush=True)
        started = time.monotonic_ns()
        with log.open("xb") as stream:
            process = subprocess.run(command, env=environment, cwd=cwd, stdout=stream, stderr=subprocess.STDOUT)
        report["commands"].append({"name": name, "argv": list(map(str, command)), "cwd": str(cwd),
                                   "elapsed_ns": time.monotonic_ns() - started, "returncode": process.returncode,
                                   "log": log.relative_to(args.out).as_posix(), "sha256": digest(log)})
        (args.out / "commands.json").write_bytes(encoded(report))
        process.check_returncode()
        return log

    report["results"] = (devices if args.suite == "devices" else ota)(src, args, run, env)
    clean(src)
    (args.out / "result.json").write_bytes(encoded(report))
    print(args.out / "result.json")


if __name__ == "__main__":
    main()
