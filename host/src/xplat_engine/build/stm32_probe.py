"""Derive read-only STM32 workstation plans. No adapter opens a port or runs a command."""
from pathlib import Path
import re
import struct
import tempfile

from xplat_engine.build.artifacts import output_lock
from xplat_engine.build.station import selected_firmware
from xplat_engine.catalog.paths import platform_root
from xplat_engine.infrastructure.files import encoded, require, sha
from xplat_engine.model.build import input_path, read_json
from xplat_engine.model.hardware import erase_boundaries
from xplat_engine.resolver.cortex_layout import partition_layout


def flash_window(ir, usage, payload, role):
    """Bind the binary and observed vector table to a complete erasable interval."""
    require(role in {"app", "boot", "staging", "a", "b"} and ir["image"] == role,
            "image role does not match the requested operation")
    layout = ir["build"]["layout"]
    request = {k: layout[k] for k in ("partitions", "stack", "heap", "dma_bank", "dma_controller")}
    require(layout == partition_layout(request, role, ir["hardware"], layout["ram"]),
            "image layout differs from physical partition")
    require(not layout["partitions"][role].get("reserved_prefix"),
            "framed partition requires its update owner, raw flash is disabled")
    start, size = layout["origin"], len(payload)
    flash = ir["hardware"]["memory"]["flash"]
    require(64 <= size <= layout["size"] and size == usage["binary_extent_bytes"],
            "binary extent differs from the linked image")
    msp, reset = struct.unpack_from("<II", payload)
    ram = ir["hardware"]["memory"][layout["ram"]]
    require(msp == ram["origin"] + ram["size"] and usage["vector_base"] == start and usage["reset_vector"] == reset and reset & 1 and
            start <= (reset & ~1) < start + size and usage["initial_msp"] == msp and msp % 8 == 0,
            "binary vectors differ from linked firmware")
    end = min(flash["origin"] + n for n in erase_boundaries(flash) if flash["origin"] + n >= start + size)
    require(end <= start + layout["size"], "erase range would enter the next partition")
    return dict(role=role, address=start, bytes=size, sha256=sha(payload), partition_bytes=layout["size"],
                erase_start=start, erase_end_exclusive=end)


def _adapter(args, profile, spec, files):
    probe, serial = args.probe, args.device
    write = args.command == "flash"
    address = f"0x{spec['payload']['address']:08x}"
    if probe in ("cubeprogrammer", "openocd"):
        require(re.fullmatch(r"[0-9A-Fa-f]{24}", serial), "expected a 24-hex-digit ST-LINK serial")
    if probe == "cubeprogrammer":
        require(write, "CubeProgrammer is a flash adapter")
        return ["STM32_Programmer_CLI", "-c", "port=SWD", "sn=" + serial, "-w", "app.bin", address, "-v"]
    if probe == "openocd":
        script = profile["openocd"]
        require(re.fullmatch(r"stm32[a-z0-9_]+", script), "unsupported OpenOCD target")
        cmd = ["openocd", "-f", "interface/stlink.cfg", "-c", "transport select swd",
               "-c", "adapter serial " + serial, "-f", f"target/{script}.cfg"]
        if write:
            return [*cmd, "-c", f"program app.bin verify exit {address}"]
        return [*cmd, "-c", "bindto 127.0.0.1", "-c", "tcl port disabled", "-c", "telnet port disabled",
                "-c", "gdb port 3333"]
    if probe == "jlink":
        require(re.fullmatch(r"[1-9][0-9]{5,9}", serial), "expected a decimal J-Link serial")
        chip = profile["jlink"]
        require(re.fullmatch(r"STM32[A-Z0-9]+", chip), "invalid J-Link chip name")
        device = ["-device", chip, "-if", "SWD", "-speed", "1000"]
        if write:
            files["flash.jlink"] = (f"SelectEmuBySN {serial}\nExitOnError 1\nConnect\nHalt\n"
                                    f"LoadFile app.bin, {address}\nVerifyBin app.bin, {address}\nExit\n").encode()
            return ["JLinkExe", *device, "-NoGui", "1", "-CommanderScript", "flash.jlink"]
        return ["JLinkGDBServerCLExe", *device, "-USB", serial, "-LocalhostOnly", "1", "-port", "3333", "-singlerun"]
    require(probe == "renode" and not write, "Renode only supports model debugging")
    require(serial == spec["board"] and "board.repl" in files, "no matching board model in the frozen test plan")
    files["debug.resc"] = (b"mach create\nmachine LoadPlatformDescription @board.repl\n"
                           b"sysbus LoadELF @app.elf\nmachine StartGdbServer 3333 true\n")
    return ["renode", "--disable-gui", "--console", "-p", "debug.resc"]


def _plan(args, image, bundle, root):
    ir = bundle["ir"]
    build = ir["build"]
    sdk = build.get("source_sdk", {})
    require(build["backend"] == "gnu" and sdk.get("adapter") == "stm32cube" and "layout" in build,
            "expected an STM32Cube GNU image")
    hw = ir["hardware"]
    chip = hw["part"]["id"]
    from xplat_engine.catalog.stm32 import PACKS, PROBES, check_package
    from xplat_engine.model.manifest import Inputs
    inputs = Inputs(root, root)
    profile = check_package(hw, inputs)
    for name in (PACKS, PROBES):
        key = "platform/" + name
        require(inputs.digests[key] == ir["inputs"].get(key), "probe profile changed after configuration")
    part = read_json(root / "platform/hardware/parts" / (chip + ".json"))
    require(part == hw["part"] and chip in sdk["identity"]["release"]["targets"] and
            ir["abi"]["part_id"] == chip and ir["abi"]["soc_id"] == hw["soc"]["id"] and
            ir["board"] == hw["board"]["id"] == ir["abi"]["board_id"] and
            ir["revision"] == hw["board"]["revision"] and hw["memory"]["flash"] == part["memory"]["flash"],
            "STM32 target, part, board or flash identity differs")
    hashes = bundle["manifest"]["files"]
    files = {}
    for key in ("app.bin", "app.elf"):
        content = (image / key).read_bytes()
        require(sha(content) == hashes[key], f"{key} changed during planning")
        files[key] = content
    window = flash_window(ir, bundle["resources"], files["app.bin"], args.role if args.role is not None else "app")
    spec = dict(action=args.command, target=args.target, board=ir["board"], revision=ir["revision"],
                part=chip, image=image.name, probe=args.probe, device=args.device, timeout=args.timeout,
                payload=window, sdk=sdk["id"], permissions="plan-only", profile_sha256=sha(encoded(profile)))
    if args.probe == "renode":
        key = ir["test"].get("files", {}).get("model")
        require(ir["test"].get("executor") == "renode-cortex" and key in ir["inputs"] and key.endswith(".repl"),
                "missing locked Renode board model")
        from xplat_engine.verification.executors.renode_cortex import registered_model
        registered_model(ir, input_path(key, {"platform": root}))
        files["board.repl"] = input_path(key, {"platform": root}).read_bytes()
        require(sha(files["board.repl"]) == ir["inputs"][key], "Renode model digest changed")
    spec["command"] = _adapter(args, profile, spec, files)
    if args.command == "flash":
        spec["verify"] = "adapter-readback"
    else:
        spec["gdb"] = ["arm-none-eabi-gdb", "-nx", "-iex", "set auto-load off", "app.elf",
                       "-ex", "target remote 127.0.0.1:3333"]
        launch = dict(name="XPlat " + args.target, type="cppdbg", request="launch", cwd="${workspaceFolder}",
                      program="${workspaceFolder}/app.elf", MIMode="gdb", miDebuggerPath=spec["gdb"][0],
                      miDebuggerServerAddress="127.0.0.1:3333", launchCompleteCommand="None")
        files[".vscode/launch.json"] = encoded(dict(version="0.2.0", configurations=[launch]))
    spec["files"] = {name: sha(data) for name, data in files.items()}
    spec["scripts"] = {name: value.decode("utf-8") for name, value in files.items()
                       if name.endswith((".json", ".jlink", ".resc"))}
    return {"state": "PLAN_ONLY", "operation": spec, "sha256": sha(encoded(spec))}, files


def plan(args):
    require(args.execute is None and args.timeout > 0 and args.command in ("flash", "debug"),
            "expected a flash or debug plan with positive timeout and no execution authorization")
    out = args.out_dir.resolve(strict=True)
    with output_lock(out, shared=True):
        try:
            image, bundle = selected_firmware(out, args.target)
            report, files = _plan(args, image, bundle, platform_root())
        except (TypeError, KeyError, AttributeError, StopIteration) as exc:
            raise ValueError(f"incomplete STM32 firmware metadata: {exc}") from exc
    if args.export_dir:
        dest = args.export_dir.absolute()
        require(not dest.exists() and not dest.is_symlink() and not dest.resolve().is_relative_to(out),
                "choose a new export directory outside the build")
        with tempfile.TemporaryDirectory(dir=dest.parent) as temp:
            folder = Path(temp) / "probe"
            folder.mkdir()
            for name, data in {**files, "operation.json": encoded(report)}.items():
                path = folder / name
                path.parent.mkdir(exist_ok=True)
                path.write_bytes(data)
            folder.rename(dest)
    return report
