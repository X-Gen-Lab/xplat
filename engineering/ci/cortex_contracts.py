"""Black-box Cortex checks using GNU readelf/nm, not the production ELF reader."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[2]


def check_image(image):
    elf = image / "app.elf"
    binary = (image / "app.bin").read_bytes()
    plan = json.loads((image / "build-ir.json").read_bytes())
    layout = plan["build"]["layout"]
    part = layout["partitions"][plan["image"]]
    start = plan["hardware"]["memory"]["flash"]["origin"] + part["offset"]
    base = start + part.get("reserved_prefix", 0)
    if base != layout["origin"] or base + len(binary) > start + part["size"]:
        raise ValueError("wrong image role, prefix or payload size")
    return check_segments(elf, binary, base)


def check_segments(elf, binary, base, load="_sidata", top="_estack"):
    data = elf.read_bytes()
    cursor = base
    segments = []
    for line in subprocess.check_output(["arm-none-eabi-readelf", "-Wl", elf], text=True).splitlines():
        row = line.split()
        if not row or row[0] != "LOAD":
            continue
        offset, addr, physical, size, memory = (int(n, 16) for n in row[1:6])
        if size != memory:
            raise ValueError("implicit loader writes")
        if not size:
            continue
        if (physical < cursor or physical + size > base + len(binary)
                or data[offset:offset + size] != binary[physical - base:physical - base + size]):
            raise ValueError("loader reaches outside the owned image or disagrees with objcopy")
        segments.append((addr, physical, size))
        cursor = physical + size
    if not segments or segments[0][1] != base or cursor != base + len(binary):
        raise ValueError("missing or incorrect load coverage")
    symbols = {}
    for line in subprocess.check_output(["arm-none-eabi-nm", "-n", elf], text=True).splitlines():
        row = line.split()
        if len(row) == 3:
            symbols[row[2]] = int(row[0], 16)
    if any(symbols[k] % 4 for k in (load, "_sdata", "_edata", "_sbss", "_ebss")):
        raise ValueError("startup copies an unaligned word")
    if struct.unpack_from("<II", binary) != (symbols[top], symbols["Reset_Handler"] | 1):
        raise ValueError("incorrect reset or stack pointer")
    size = symbols["_edata"] - symbols["_sdata"]
    if size and (symbols["_sdata"], symbols[load], size) not in segments:
        raise ValueError("startup copy does not match the data load segment")
    return segments


def legacy(work):
    """Build both published Make entry points, outside the working tree."""
    project = ROOT / "examples/hardware/g474-link"
    subprocess.run(["sh", project / "restore-kernel.sh", work], check=True)
    for mode in ("bare", "freertos", "g474"):
        out = work / mode
        runtime = mode == "g474"
        args = ["g474"] if runtime else ["MODE=" + mode]
        subprocess.run(["make", "-C", ROOT / "tests/device/runtime" if runtime else project,
                        "KERNEL=" + str(work / "FreeRTOS-Kernel"), "BUILD=" + str(out), *args], check=True)
        image = out / ("g474" if runtime else "app")
        print(mode, check_segments(image.with_suffix(".elf"), image.with_suffix(".bin").read_bytes(),
                                    0x08000000, "_ldata", "_stack_top"))


def invalid_images(source, output):
    """Keep the outer checksums valid to reach the actual offline load and receipt checks."""
    with tempfile.TemporaryDirectory() as folder:
        image = Path(folder) / "current"
        shutil.copytree(output / "current", image, ignore=shutil.ignore_patterns("*.zip"))
        elf = (image / "app.elf").read_bytes()
        ph = struct.unpack_from("<I", elf, 28)[0]
        address = struct.unpack_from("<I", elf, ph + 12)[0]
        if struct.unpack_from("<I", elf, ph)[0] != 1:
            raise ValueError("missing initial load record")
        receipt = json.loads((image / "test-result.json").read_bytes())
        receipt["execution"]["artifacts_sha256"] = "0" * 64
        for name, payload, message in (
                ("app.elf", elf[:ph + 12] + struct.pack("<I", address - 512) + elf[ph + 16:], "PT_LOAD"),
                ("app.elf", elf[:ph + 20] + struct.pack("<I", 0) + elf[ph + 24:], "PT_LOAD"),
                ("app.hex", b":00000001FF\n", "Intel HEX"),
                ("test-result.json", json.dumps(receipt).encode(), "test receipt")):
            manifest = json.loads((output / "current/manifest.json").read_bytes())
            manifest["files"][name] = hashlib.sha256(payload).hexdigest()
            (image / "manifest.json").write_text(json.dumps(manifest))
            (image / name).write_bytes(payload)
            result = subprocess.run([sys.executable, ROOT / "xplat.py", "verify", "--project", "project.json",
                                     "--out-dir", folder], cwd=source, capture_output=True, text=True, timeout=30)
            if not result.returncode or message not in result.stderr:
                raise ValueError(f"{name}: unexpected offline verification: {result.stderr}")
            print("rejected", name, result.stderr.strip(), flush=True)
            shutil.copyfile(output / "current" / name, image / name)


def exercise(work):
    source = work / "consumer"
    shutil.copytree(ROOT / "examples/stm32", source)
    output = work / "images"
    main = source / "main.c"
    template = main.read_text()
    marker = "    xp_result = samples[0];"
    if template.count(marker) != 1:
        raise ValueError("application fixture changed")
    prefix = template.split(marker)[0]
    original = json.loads((source / "project.json").read_text())

    def run(command, *extra, success=True, error=""):
        result = subprocess.run([sys.executable, ROOT / "xplat.py", command, "--project", "project.json",
                                 "--out-dir", output, *extra], cwd=source, text=True, capture_output=True, timeout=130)
        print(case, command, result.returncode, result.stderr[:200].strip(), flush=True)
        if (result.returncode == 0) != success or error not in result.stderr or "Traceback" in result.stderr:
            raise ValueError(f"{case}: unexpected {command} result: {result.stderr[-1000:]}")

    for case, body, error in (
            ("returned", "return 0;", ""),
            ("nonzero", "return 23;", "application exit: 23"),
            ("wrong-value", "++xp_result; return 23;", "symbols"),
            ("late-fault", '__asm volatile("udf #0"); return 0;', "fault"),
            ("unfinished", "for (;;) {}", "did not reach returned"),
            ("stalled", "for (;;) {}", "no application progress"),
            ("restored", "return 0;", "")):
        main.write_text(prefix + marker + "\n    " + body + "\n}\n")
        project = json.loads(json.dumps(original))
        if case == "stalled":
            project["tests"][project["target"]].update(completion="running", progress="xp_result")
        (source / "project.json").write_text(json.dumps(project))
        run("configure")
        run("test", "--locked", success=not error, error=error)
        run("verify", "--require-test", success=not error)
        run("package", "--locked", success=not error)
        if not error:
            check_image(output / "current")
    invalid_images(source, output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--image", type=Path)
    parser.add_argument("--legacy-make", action="store_true")
    args = parser.parse_args()
    if args.legacy_make:
        with tempfile.TemporaryDirectory() as directory:
            legacy(Path(directory).resolve())
    elif args.image:
        print(check_image(args.image))
    else:
        with tempfile.TemporaryDirectory() as directory:
            exercise(Path(directory))
