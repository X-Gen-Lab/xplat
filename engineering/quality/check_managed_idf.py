#!/usr/bin/env python3
"""Recreate both managed IDF consumers outside the checkout from reviewed registry inputs."""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
if not __package__:
    sys.path[:0] = [str(ROOT), str(ROOT / "host/src")]

from engineering.quality.check_idf_sdk import clean_source
from engineering.release.esp_delivery import managed_members
from engineering.release.release_matrix import digest, document, encoded, require
from xplat_engine.infrastructure.toolchain import build_env
from xplat_engine.model.native_sdk import installation_for

OBSERVATIONS = {
    "managed-qr": ("XPLAT PASS enrollment QR width=25", ["esp_qrcode_generate", "qrcodegen_encodeText"]),
    "managed-touch": ("XPLAT PASS touch invalid IO rejected before transfer",
                      ["esp_lcd_touch_new_i2c_ft5x06", "esp_lcd_touch_register_interrupt_callback"]),
}


def check_wheel(src, executable, env, cwd):
    """Check the installed code and platform against this clean source revision."""
    script = ("import json, xplat_engine, yaml; from importlib.metadata import version; "
              "print(json.dumps([xplat_engine.__file__, version('xplat-engine')]))")
    location, version = json.loads(subprocess.check_output(
        [executable.parent / "python", "-I", "-c", script], cwd=cwd, env=env))
    host = Path(location).resolve().parent
    require(not host.is_relative_to(ROOT) and version == src.layout.version,
            "expected the released XPlat wheel in a separate virtual environment")
    for name in src.blob("host/packaging/files.txt").decode().splitlines():
        dest = host / name.removeprefix("host/src/xplat_engine/") if name.startswith("host/") else host / "_platform" / name
        require(not dest.resolve().is_relative_to(ROOT) and digest(dest) == digest(ROOT / name),
                f"installed wheel differs from checkout: {name}")
    return version


def run_cli(executable, command, directory, env, log):
    with log.open("wb") as output:
        subprocess.run([executable, *command], cwd=directory, env=env, check=True, stdout=output, stderr=subprocess.STDOUT)


def consume(src, example, cache, project, executable, env):
    project.mkdir()
    base = "examples/native/" + example + "/"
    for name in src.git("ls-tree", "-r", "--name-only", src.commit, "--", base).decode().splitlines():
        path = project / name.removeprefix(base)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(src.blob(name))
    deps, out = project / "deps", project / "result"
    run_cli(executable, ["idf", "prepare", "--sdk", "esp-idf@5.5.6", "--manifest", "idf_component.yml",
                         "--from-cache", cache, "--target", "esp32c3", "--out-dir", deps],
            project, env, project / "restore.log")

    def inventory(root):
        return {p.relative_to(root).as_posix(): digest(p) for p in root.rglob("*") if p.is_file()}

    original = inventory(cache)
    require(inventory(deps) == original, f"{example}: offline restore changed the cache")
    for name in original:
        (deps / name).chmod(0o444)
    args = ["--project", "project.json", "--out-dir", out]
    run_cli(executable, ["configure", *args], project, env, project / "configure.log")
    lock = (out / "platform.lock").resolve()
    lock.chmod(0o444)
    before = digest(lock)
    run_cli(executable, ["test", "--locked", *args], project, env, project / "test.log")
    run_cli(executable, ["verify", "--require-test", *args], project, env, project / "verify.json")
    current = out / "current"
    require(digest(lock) == before == digest(current / "platform.lock") and inventory(deps) == original,
            f"{example}: read-only lock or managed inputs changed")
    result = document((current / "test-result.json").read_bytes())
    expected, symbols = OBSERVATIONS[example]
    require(result["level"] == "model" and result["model"] == "esp32c3" and result["exit_code"] == 0
            and {"console": expected} in result["observations"], f"{example}: missing application observation")
    ir = document((current / "build-ir.json").read_bytes())
    managed = ir["esp_idf"]["managed"]
    if example == "managed-touch":
        edges = managed["espressif__esp_lcd_touch_ft5x06"]["vendor_edges"]
        require(edges["requires"] == ["espressif__esp_lcd_touch"], "Touch lost its public transitive dependency")
    tools = document(lock.read_bytes())["tools"]
    selected = installation_for(ir["build"]["config"])
    search = (str(Path(selected["root"]) / "riscv32-esp-elf/bin") if selected else env["PATH"])
    nm = shutil.which("riscv32-esp-elf-nm", path=search)
    require(nm and digest(Path(nm)) == tools["compiler_programs"]["nm"], "GNU nm differs from locked identity")
    listing = subprocess.check_output([nm, "--defined-only", current / "app.elf"], text=True, env=env, cwd=project)
    require(set(symbols) <= {row.split()[-1] for row in listing.splitlines() if row.split()},
            f"{example}: missing linked registry symbols")
    link_map = (current / "link.map").read_text()
    for name, row in managed.items():
        require(all(f"lib{name}.a({Path(unit).name}.obj)" in link_map for unit in row["sources"]),
                f"{example}: missing mapped translation units for {name}")
    return {"components": managed, "symbols": symbols, "test": result, "verified": document(
        (project / "verify.json").read_bytes()), "lock_sha256": before, "managed_sha256": original["managed.json"]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--revision", required=True)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--qr", required=True, type=Path)
    parser.add_argument("--touch", required=True, type=Path)
    parser.add_argument("--xplat", required=True, type=Path, help="absolute installed wheel CLI path")
    args = parser.parse_args()
    out = args.out.resolve()
    src = clean_source(args.revision, out)
    executable = args.xplat.resolve()
    caches = {"managed-qr": args.qr.resolve(), "managed-touch": args.touch.resolve()}
    managed_members(src, caches)
    home = out / "home"
    home.mkdir()
    env = dict(build_env(), HOME=str(home), PIP_NO_INDEX="1", GIT_ALLOW_PROTOCOL="",
               PYTHONDONTWRITEBYTECODE="1", IDF_COMPONENT_MANAGER="0")
    for key in ("XPLAT_NATIVE_PYTHON", "XPLAT_SDK_HOME", "IDF_PATH", "IDF_TOOLS_PATH"):
        if key in os.environ:
            env[key] = str(Path(os.environ[key]).absolute())
    version = check_wheel(src, executable, env, out)
    rows = {key: consume(src, key, cache, out / key, executable, env) for key, cache in caches.items()}
    managed_members(src, {key: out / key / "deps" for key in caches})
    receipt = {"schema": 1, "commit": src.commit, "wheel_version": version, "consumers": rows}
    (out / "result.json").write_bytes(encoded(receipt))
    print(out / "result.json")


if __name__ == "__main__":
    main()
