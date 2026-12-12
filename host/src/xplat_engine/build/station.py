"""Plan and run one explicitly authorized ESP-IDF workstation operation."""
from contextlib import contextmanager
from datetime import datetime, timezone
import fcntl
import os
from pathlib import Path
import re
import shlex
import shutil
import sys
import tempfile
import uuid

from xplat_engine.backends.native.configuration import kconfig_values
from xplat_engine.backends.native.environment import python_identity
from xplat_engine.build.artifacts import output_lock
from xplat_engine.infrastructure.files import encoded, file_hash, inventory, publish, require, sha
from xplat_engine.model.build import read_json
from xplat_engine.model.flash import validate_layout
from xplat_engine.model.native_sdk import activate, installation_for, release_name
from xplat_engine.verification import idf_device
from xplat_engine.verification.images import inspect_bundle
from xplat_engine.verification.process import run_observer


def _firmware(out, target):
    image = (out / "current").resolve(strict=True)
    require(image.parent == out / "generations" and image.name == "image-" + sha(encoded(inventory(image))),
            "selected generation has changed")
    bundle = inspect_bundle(image)
    plan = bundle["ir"]
    require(plan["target"] == target, "workstation target does not match the selected image")
    require(plan["build"]["config"].get("framework") == "esp-idf", "expected an ESP-IDF firmware image")
    for name in ("platform.lock", "build-ir.json"):
        require(file_hash(out / name) == file_hash(image / name), f"stale firmware after configure: {name}")
    require(file_hash(image / "sdkconfig") == bundle["lock"]["compiler_headers"]["configuration"],
            "effective configuration does not match the lock")
    flash = read_json(image / "flash-plan.json")
    require(flash["chip"] == plan["build"]["config"]["board"] == plan["abi"]["soc_id"], "chip identity differs")
    actual = read_json(image / "flasher_args.json")
    require(actual["flash_settings"] == flash["flash_settings"] and
            actual["flash_files"] == {hex(entry["offset"]): entry["file"] for entry in flash["images"]},
            "flash plan differs from the checked IDF outputs")
    for item in flash["images"]:
        name = item["file"]
        require(bundle["manifest"]["files"].get(name) == item["sha256"] and
                (image / name).stat().st_size == item["bytes"], f"flash payload differs: {name}")
    values = kconfig_values(image / "sdkconfig")
    config = {key[7:]: (v == "y" if v in ("y", "n") else v.strip('"') if isinstance(v, str) else v)
              for key, v in values.items()}
    rows = validate_layout(flash["images"], (image / "partition-table.bin").read_bytes(), flash["flash_settings"], config)
    require(flash["partitions"] == rows, "partition table and delivery plan differ")
    return image, bundle, flash


def _commands(spec, flash, prefix, python):
    chip, action, port = spec["chip"], spec["action"], spec["port"]
    if action == "flash":
        settings = flash["flash_settings"]
        argv = [python, "-I", str(Path(idf_device.__file__).resolve()), port, spec["device"], chip]
        for name in ("flash_mode", "flash_freq", "flash_size"):
            argv.extend(["--" + name, settings[name]])
        for item in flash["images"]:
            argv.extend([hex(item["offset"]), item["file"]])
        return argv
    if action == "monitor":
        return [python, "-I", "-m", "esp_idf_monitor", "--no-reset", "--make", "false",
                "--target", chip, "--toolchain-prefix", prefix, "--port", port,
                "--baud", str(spec["baud"]), "app.elf"]
    # GDB starts and owns the local OpenOCD pipe. No TCP service or remote console.
    probe = spec["device"]
    require(re.fullmatch(r"[A-Za-z0-9_.:-]+", probe) and re.fullmatch("esp[a-z0-9]+", chip),
            "invalid JTAG adapter serial or chip")
    config = f"board/{chip}-{spec['interface']}.cfg"
    openocd = ["openocd", "-f", config, "-c", f"adapter serial {probe}", "-c", "gdb port pipe",
               "-c", "tcl port disabled", "-c", "telnet port disabled", "-c", "log_output openocd.log"]
    return [prefix + "gdb", "-nx", "-iex", "set auto-load off", "app.elf", "-ex",
            "target extended-remote | " + shlex.join(openocd)]


@contextmanager
def _lease(resource):
    base = Path(tempfile.gettempdir()) / f"xplat-ports-{os.getuid()}"
    base.mkdir(mode=0o700, exist_ok=True)
    require(not base.is_symlink() and base.stat().st_uid == os.getuid() and not base.stat().st_mode & 0o077,
            "workstation lock directory is not private")
    with (base / sha(resource.encode())).open("a") as stream:
        try:
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise ValueError(f"device already in use: {resource}") from error
        yield


def _run(spec, image, bundle, env, temp):
    argv = spec["command"]
    if spec["action"] == "debug":
        for name in (argv[0], "openocd"):
            binary = shutil.which(name, path=env["PATH"])
            require(binary, f"missing debug tool: {name}")
            require(file_hash(Path(binary)) == spec["tools"][name], f"debug program changed: {name}")
    else:
        record = python_identity(argv[0], env)
        require(record["python_distributions"] == bundle["lock"]["tools"]["python_distributions"],
                "workstation Python differs from the frozen ESP-IDF environment")
        if spec["action"] == "monitor":
            check = ("import sys,os;from serial.tools.list_ports import comports;"
                     "sys.exit(not any(os.path.realpath(x.device)==os.path.realpath(sys.argv[1]) "
                     "and x.serial_number==sys.argv[2] for x in comports()))")
            run_observer([argv[0], "-I", "-c", check, spec["port"], spec["device"]], env=env, check=True, timeout=10)
    for name, digest in bundle["manifest"]["files"].items():
        if name.endswith((".bin", ".elf")):
            shutil.copyfile(image / name, temp / name)
            require(file_hash(temp / name) == digest, f"payload changed before operation: {name}")
    run_observer(argv, env=env, cwd=temp, check=True, timeout=spec["timeout"])


def operate(args):
    out = args.out_dir.resolve(strict=True)
    require(args.timeout > 0, "timeout must be positive")
    require(args.device.strip() and not args.device.startswith("-"), "supply a device identity")
    if args.command != "debug":
        require(args.port.startswith("/dev/") and ".." not in Path(args.port).parts, "select a /dev serial port")
    if args.command == "flash":
        require(re.fullmatch(r"(?:[a-fA-F0-9]{2}:){5}[a-fA-F0-9]{2}", args.device), "select the base MAC address")
        args.device = args.device.lower()
    if args.command == "monitor":
        require(0 < args.baud <= 5000000, "invalid serial rate")
    with output_lock(out, shared=True):
        image, bundle, flash = _firmware(out, args.target)
        config = bundle["ir"]["build"]["config"]
        prefix = bundle["lock"]["tools"]["sdk_toolchain"]["prefix"]
        require(re.fullmatch("[a-z0-9-]+-", prefix), "invalid SDK toolchain")
        env = dict(os.environ)
        entry = installation_for(config)
        if entry:
            _, python = activate(Path(entry["root"]), release_name(config), env)
        else:
            python = os.getenv("XPLAT_NATIVE_PYTHON", sys.executable)
        spec = dict(action=args.command, target=args.target, chip=flash["chip"], board=bundle["ir"]["board"],
                    revision=bundle["ir"]["revision"], image=image.name, timeout=args.timeout,
                    device=args.device, port=getattr(args, "port", None), tools={},
                    interface=getattr(args, "interface", None), baud=getattr(args, "baud", None))
        spec["command"] = _commands(spec, flash, prefix, str(python))
        if args.command == "debug":
            for name in (spec["command"][0], "openocd"):
                binary = shutil.which(name, path=env["PATH"])
                spec["tools"][name] = file_hash(Path(binary)) if binary else None
        else:
            spec["tools"]["python"] = file_hash(Path(python))
        token = sha(encoded(spec))
        record = {"operation": spec, "sha256": token, "state": "PLAN_ONLY"}
        if not args.execute:
            return record
        history = out / "operations"
        history.mkdir(exist_ok=True)
        receipt = history / (uuid.uuid4().hex + ".json")
        record.update(state="STARTED", started=datetime.now(timezone.utc).isoformat())
        publish(receipt, encoded(record))
        try:
            require(token == args.execute, "execution scope differs from the reviewed operation SHA-256")
            resource = ("jtag/" + args.device if args.command == "debug" else str(Path(args.port).resolve(strict=True)))
            with _lease(resource), tempfile.TemporaryDirectory() as tmp:
                _run(spec, image, bundle, env, Path(tmp))
        except BaseException as error:
            record.update(state="CANCELLED" if isinstance(error, KeyboardInterrupt) else "FAILED", error=str(error))
            raise
        else:
            record["state"] = "COMPLETED"
        finally:
            record["finished"] = datetime.now(timezone.utc).isoformat()
            publish(receipt, encoded(record))
        return record
