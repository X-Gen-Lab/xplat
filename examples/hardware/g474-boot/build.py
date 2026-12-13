#!/usr/bin/env python3
"""Build independent STM32G474 images or qualify the copy policy using a new test key."""
import argparse
import gzip
import hashlib
import importlib.util
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

from sources import unpack


PORT = Path(__file__).resolve().parent
ROOT = PORT.parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "host/src")]
from engineering.governance import update_layouts
from xplat_engine.model.cortex_image import load_segments


def load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def board(material, public):
    generator = load_module("uff_board", material / "uff/tools/config/board_config.py")
    raw = next(p for p in update_layouts.load()["profiles"] if p["id"] == update_layouts.G4)
    summary = update_layouts.validate(raw)
    roles = {"boot": "boot", "app": "primary", "staging": "secondary", "meta-a": "state0",
             "meta-b": "state1", "reserve": "reserved"}
    parts = {roles[r["name"]]: [r["start"] - raw["flash_base"], r["size"]] for r in raw["regions"]}
    dev = {"cpu": "cortex-m4", "family": "g4", "flash_base": raw["flash_base"],
           "sram_base": 0x20000000, "sram_size": 16384, "program_unit": raw["program_bytes"],
           "sector_runs": [[raw["flash_bytes"] // raw["erase_bytes"], raw["erase_bytes"]]],
           "vector_alignment": 512, "irq_banks": 4, "hsi_hz": 16000000}
    assembly = {"schema": 1, "board": raw["board"], "device": "stm32g474ret6",
                "vendor_id": 0x58504c54, "product_id": 0x474, "component_id": 1,
                "hardware_revision": 1, "strategy": "copy", "max_attempts": 2,
                "envelope_size": summary["header_bytes"], "partitions": parts}
    # This local G4 port supplies the additional explicitly reviewed board/device pair.
    generator.BOARD_DEVICE[assembly["board"]] = assembly["device"]
    profile = generator.validate(assembly, dev)
    key = public.read_bytes()
    generator.validate_key(key)
    path = material / "generated"
    path.mkdir(exist_ok=True)
    for name, text in generator.render(profile, dev, key, 1, None, None).items():
        if name.endswith(".ld"):
            # This port owns the file layout. Keep the pinned upstream geometry
            # and separate both RAM copies from flash and the retained mailbox.
            text = text.replace("SECTIONS {", """PHDRS {
    rom PT_LOAD FLAGS(5);
    init PT_LOAD;
    root PT_LOAD;
}
SECTIONS {""")
            text = text.replace("> FLASH\n", "> FLASH :rom\n")
            text = text.replace("RAM AT > FLASH :rom", "RAM AT > FLASH :init")
            text = text.replace("ROOTRAM AT > FLASH :init", "ROOTRAM AT > FLASH :root")
            text = text.replace("> RAM\n", "> RAM :NONE\n").replace("> MAIL\n", "> MAIL :NONE\n")
            text = text.replace("_estack = ORIGIN", """ASSERT((_sidata | _sdata | _edata | _sbss | _ebss | _siroot) % 4 == 0, "word copy")
    _estack = ORIGIN""")
        (path / name).write_text(text)
    return profile


def cmake(material, cross):
    work = material.parent / ("arm" if cross else "host")
    command = ["cmake", "-S", PORT, "-B", work, "-G", "Ninja", f"-DMATERIAL={material}"]
    if cross:
        command.append(f"-DCMAKE_TOOLCHAIN_FILE={PORT / 'arm.cmake'}")
    subprocess.run(command, check=True)
    subprocess.run(["cmake", "--build", work, "--parallel", "4"], check=True)
    return work


def record(products, profile):
    files = sorted(p for p in products.iterdir() if p.name != "records.json")
    info = {"board": profile["board"], "device": profile["device"], "public_key_usage": "test only",
            "strategy": profile["strategy"], "envelope_bytes": profile["envelope_size"],
            "primary_payload_address": profile["addresses"]["primary"],
            "max_trial_boots": profile["max_attempts"], "physical_hil": "not_executed",
            "arm_gcc": subprocess.check_output(["arm-none-eabi-gcc", "--version"], text=True).splitlines()[0],
            "sha256": {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in files}}
    (products / "records.json").write_text(json.dumps(info, indent=2) + "\n")


def run(out, public):
    out.mkdir(parents=True, exist_ok=True)
    if any(out.iterdir()):
        raise ValueError(f"choose an empty output directory: {out}")
    material = out / "inputs"
    unpack(material)
    codec = load_module("uff_image", material / "tools/uff_image.py")
    with tempfile.TemporaryDirectory() as temporary:
        private = Path(temporary) / "development.pem"
        products = out / "products"
        products.mkdir()
        test_pub = products / "test-public.sec1"
        if public is None:
            codec.keygen(private, test_pub)
        else:
            shutil.copyfile(public, test_pub)
        profile = board(material, test_pub)
        arm = cmake(material, True)
        for name in ("boot", "app", "recovery"):
            address = (profile["addresses"]["primary"] if name != "boot"
                       else profile["flash_base"] + profile["partitions"]["boot"][0])
            load_segments((arm / f"{name}.elf").read_bytes(), address, (arm / f"{name}.bin").read_bytes())
            for ext in ("map", "elf"):
                raw = (arm / f"{name}.{ext}").read_bytes()
                (products / f"{name}.{ext}.gz").write_bytes(gzip.compress(raw, mtime=0))
        shutil.copyfile(arm / "boot.bin", products / "boot.bin")
        if public is not None:
            return

        base = {"vendor": profile["vendor_id"], "product": profile["product_id"],
                "component": profile["component_id"], "key_id": 1,
                "hw_min": profile["hardware_revision"], "hw_max": profile["hardware_revision"],
                "min_boot": profile["boot_version"], "link_address": profile["addresses"]["primary"],
                "envelope_size": profile["envelope_size"]}
        app = (arm / "app.bin").read_bytes()
        rescue = (arm / "recovery.bin").read_bytes()
        field = next(p for p in update_layouts.load()["profiles"] if p["id"] == update_layouts.G4)
        for firmware in (app, rescue):
            update_layouts.check_image(field, len(firmware), base["envelope_size"])
        images = out / "vectors"
        images.mkdir()
        foreign = Path(temporary) / "foreign.pem"
        codec.keygen(foreign, Path(temporary) / "foreign.sec1")
        targets = [("old", rescue, 5, private, {}), ("app", app, 6, private, {}),
                   ("wrong-board", app, 6, private, {"product": base["product"] + 1}),
                   ("wrong-key", app, 6, foreign, {}), ("low-counter", app, 4, private, {}),
                   ("bad-vector", b"\0" * 8 + app[8:], 6, private, {})]
        targets.append(("recovery", rescue, 7, private, {}))
        # Sign the first disallowed size. The service receives only the envelope at BEGIN.
        too_large = bytes(profile["partitions"]["primary"][1] - base["envelope_size"] + 1)
        targets.append(("oversize", too_large, 6, private, {}))
        for name, payload, counter, key, override in targets:
            options = {**base, "version": {4:"0.9.0", 5:"1.0.0", 6:"1.1.0", 7:"1.1.1"}[counter],
                       "counter": counter, **override}
            raw = codec.pack_image(key, payload, **options)
            (images / f"{name}.ufi").write_bytes(raw[:base["envelope_size"]] if name == "oversize" else raw)
            if name in ("app", "recovery"):
                codec.verify_image(raw, test_pub.read_bytes())
                (products / f"{name}.ufi").write_bytes(raw)
        host = cmake(material, False)
        test = subprocess.run([host / "boot_model", *[images / (name + ".ufi")
                              for name, *_ in targets]], capture_output=True, text=True)
        print(test.stdout, end="")
        print(test.stderr, file=sys.stderr, end="")
        test.check_returncode()
        (products / "model.txt").write_text(test.stdout + test.stderr)
        record(products, profile)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--public-key", type=Path, help="build only; 65-byte SEC1 public point")
    args = parser.parse_args()
    run(args.out.resolve(), args.public_key)


if __name__ == "__main__":
    main()
