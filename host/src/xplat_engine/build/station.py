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
from xplat_engine.backends.native.toolchain import probe
from xplat_engine.build.artifacts import output_lock
from xplat_engine.build.frozen import engine_fingerprint
from xplat_engine.infrastructure.files import encoded, file_hash, inventory, publish, require, sha
from xplat_engine.infrastructure.tool_inputs import ToolFiles
from xplat_engine.infrastructure.toolchain import build_env
from xplat_engine.model.build import read_json
from xplat_engine.model.flash import capacity, validate_layout
from xplat_engine.model.native_sdk import activate, installation_for, release_name
from xplat_engine.verification import idf_device
from xplat_engine.verification.images import inspect_bundle
from xplat_engine.verification.process import run_observer


def selected_firmware(out, target):
    """Bind a workstation plan to the immutable successful image and current configuration."""
    image = (out / "current").resolve(strict=True)
    require(image.parent == out / "generations" and image.name == "image-" + sha(encoded(inventory(image))),
            "selected generation has changed")
    bundle = inspect_bundle(image)
    plan = bundle["ir"]
    require(plan["target"] == target, "workstation target does not match the selected image")
    for name in ("platform.lock", "build-ir.json"):
        require(file_hash(out / name) == file_hash(image / name), f"stale firmware after configure: {name}")
    return image, bundle


def _firmware(out, target):
    image, bundle = selected_firmware(out, target)
    plan = bundle["ir"]
    require(plan["build"]["config"].get("framework") == "esp-idf", "expected an ESP-IDF firmware image")
    require(file_hash(image / "sdkconfig") == bundle["lock"]["compiler_headers"]["configuration"],
            "effective configuration does not match the lock")
    flash = read_json(image / "flash-plan.json")
    require(flash["chip"] == plan["build"]["config"]["board"] == plan["abi"]["soc_id"], "chip identity differs")
    require(capacity(flash["flash_settings"]["flash_size"]) == plan["hardware"]["storage"]["flash_bytes"],
            "flash plan differs from physical board capacity")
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
    argv = [python, "-I", str(Path(idf_device.__file__).resolve()), port, spec["device"], chip]
    if action == "flash":
        settings = flash["flash_settings"]
        for name in ("flash_mode", "flash_freq", "flash_size"):
            argv.extend(["--" + name, settings[name]])
        for item in flash["images"]:
            argv.extend([hex(item["offset"]), item["file"]])
        return argv
    if action == "monitor":
        return [*argv, "monitor", "--toolchain-prefix", prefix, "--baud", str(spec["baud"]), "app.elf"]
    # GDB starts and owns the local OpenOCD pipe. No TCP service or remote console.
    probe = spec["device"]
    require(re.fullmatch(r"[A-Za-z0-9_.:-]+", probe) and re.fullmatch("esp[a-z0-9]+", chip),
            "invalid JTAG adapter serial or chip")
    config = f"board/{chip}-{spec['interface']}.cfg"
    debug = spec.get("debug", {})
    openocd = [debug.get("openocd", "openocd"), "-f", debug.get("config", config),
               "-c", f"adapter serial {probe}", "-c", "gdb port pipe",
               "-c", "tcl port disabled", "-c", "telnet port disabled", "-c", "log_output openocd.log"]
    connect = "target extended-remote | " + shlex.join(openocd)
    return [debug.get("gdb", prefix + "gdb"), "-nx", "-iex", "set auto-load off", "app.elf", "-x", connect]


def _debug_scripts(connect):
    # Separate -ex commands continue after a connection error. Within a sourced GDB file
    # the first error stops evaluation, so only an established session can set this flag.
    return {"connect.gdb": "set $xplat_connected = 0\n" + connect + "\n"
                           "set $xplat_connected = 1\nset logging file xplat-connected\n"
                           "set logging overwrite on\nset logging redirect on\nset logging enabled on\n"
                           "echo XPLAT_CONNECTED\\n\nset logging enabled off\n",
            "require.gdb": "if !$xplat_connected\n  quit 1\nend\n"}


def _debug_paths(spec, prefix, env):
    def binary(name):
        found = shutil.which(name, path=env["PATH"])
        require(found, f"missing debug tool: {name}")
        require(str(found).isprintable(), f"invalid debugger path: {found!r}")
        return Path(found).resolve()

    openocd = binary("openocd")
    scripts = openocd.parent.parent / "share/openocd/scripts"
    config = scripts / "board" / f"{spec['chip']}-{spec['interface']}.cfg"
    require(config.is_file(), f"no OpenOCD board configuration for this chip and interface: {config}")
    return dict(openocd=str(openocd), config=str(config), scripts=str(scripts), gdb=str(binary(prefix + "gdb")))


def _tool_inputs(spec, env):
    observed = ToolFiles(env)
    result = {"engine_sha256": sha(encoded(engine_fingerprint()))}
    if spec["action"] == "debug":
        paths = spec["debug"]
        scripts = Path(paths["scripts"])
        result["config_sha256"] = observed.digest(paths["config"])
        # Board cfg files use Tcl 'find' dynamically. Bind the whole shipped script directory.
        result["scripts_sha256"] = sha(encoded({p.relative_to(scripts).as_posix(): observed.digest(p)
                                                for p in scripts.rglob("*") if p.is_file()}))
        for name in ("gdb", "openocd"):
            result[name] = observed.program(paths[name])
        # Espressif GDB dispatches to a sibling binary and loads the chip-specific Xtensa library.
        base = Path(paths["gdb"]).parent.parent
        result["gdb_runtime_sha256"] = sha(encoded({p.relative_to(base).as_posix(): observed.digest(p)
                                                    for rule in ("bin/*-esp-elf-gdb-*", "lib/xtensa_*.so")
                                                    for p in base.glob(rule) if p.is_file()}))
    else:
        argv = spec["command"]
        result["python"] = observed.program(argv[0])
        result["helper_sha256"] = observed.digest(argv[2])
        if spec["action"] == "monitor":
            decoder = observed.executable(argv[argv.index("--toolchain-prefix") + 1] + "addr2line")
            result["addr2line"] = observed.program(decoder)
    observed.verify()
    return result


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
    # Re-probe the selected SDK, drivers, Python wheel files and constraints before touching a port.
    # The build executor is separate from the workstation operation and is never launched here.
    _, actual = probe(bundle["ir"], build_env())
    expected = {key: value for key, value in bundle["lock"]["tools"].items() if key != "executor"}
    require(actual == expected, "workstation SDK or tools differ from the frozen ESP-IDF environment")
    argv = list(spec["command"])
    for name, digest in bundle["manifest"]["files"].items():
        if name.endswith((".bin", ".elf")):
            shutil.copyfile(image / name, temp / name)
            require(file_hash(temp / name) == digest, f"payload changed before operation: {name}")
    env = dict(env, HOME=str(temp), PIP_NO_INDEX="1", GIT_ALLOW_PROTOCOL="")
    if spec["action"] == "debug":
        env["OPENOCD_SCRIPTS"] = spec["debug"]["scripts"]
        for name, content in spec["scripts"].items():
            (temp / name).write_text(content)
    else:
        helper = temp / "idf_device.py"
        shutil.copyfile(argv[2], helper)
        require(file_hash(helper) == spec["tools"]["helper_sha256"], "device helper changed before operation")
        argv[2] = str(helper)
    require(spec["tools"] == _tool_inputs(spec, env), "workstation tool inputs changed before operation")
    run_observer(argv, env=env, cwd=temp, check=True, timeout=spec["timeout"])
    if spec["action"] == "debug":
        marker = temp / "xplat-connected"
        require(marker.is_file() and marker.read_bytes() == b"XPLAT_CONNECTED\n",
                "GDB did not establish the requested OpenOCD session")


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
        env = build_env()
        if "TERM" in os.environ:
            env["TERM"] = os.environ["TERM"]
        entry = installation_for(config)
        if entry:
            _, python = activate(Path(entry["root"]), release_name(config), env)
        else:
            python = os.getenv("XPLAT_NATIVE_PYTHON", sys.executable)
        spec = dict(action=args.command, target=args.target, chip=flash["chip"], board=bundle["ir"]["board"],
                    revision=bundle["ir"]["revision"], image=image.name, timeout=args.timeout,
                    device=args.device, port=getattr(args, "port", None), tools={},
                    interface=getattr(args, "interface", None), baud=getattr(args, "baud", None))
        spec["native_tools_sha256"] = sha(encoded(bundle["lock"]["tools"]))
        spec["flash_plan_sha256"] = sha(encoded(flash))
        if args.command == "debug":
            spec["debug"] = _debug_paths(spec, prefix, env)
        spec["command"] = _commands(spec, flash, prefix, str(python))
        if args.command == "debug":
            spec["scripts"] = _debug_scripts(spec["command"].pop())
            spec["command"].extend(["connect.gdb", "-x", "require.gdb"])
        spec["tools"] = _tool_inputs(spec, env)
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
