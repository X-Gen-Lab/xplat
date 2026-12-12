#!/usr/bin/env python3
"""Cold build the exact published XPlat component SDK in an independent IDF project."""
import argparse
from pathlib import Path
import shlex
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
if not __package__:
    sys.path[:0] = [str(ROOT), str(ROOT / "host/src")]

from engineering.release.esp_delivery import archive, component_members
from engineering.release.rc_inventory import relative
from engineering.release.release_layout import Source
from engineering.release.release_matrix import digest, document, encoded, require
from engineering.release.release_sbom import read_zip, sha
from xplat_engine.backends.native.environment import native_env
from xplat_engine.backends.native.toolchain import probe
from xplat_engine.infrastructure.toolchain import build_env


def clean_source(revision, out):
    src = Source(revision)
    require(src.git("rev-parse", "HEAD").decode().strip() == src.commit and not src.git("status", "--porcelain"),
            "require a clean checkout of the specified revision")
    require(not out.is_relative_to(ROOT) and not out.exists(), "choose an unused path outside the checkout")
    out.mkdir(parents=True)
    return src


def build_consumer(src, out, target, jobs, supplied):
    package = out / f"xplat-idf-sdk-{src.layout.version}.zip"
    archive(package, component_members(src))
    if supplied:
        require(digest(package) == digest(supplied), "component ZIP differs from independently reconstructed bytes")
    members = read_zip((supplied or package).read_bytes())
    project, build = out / "consumer", out / "build"
    for name, data in members.items():
        path = project / relative(name)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)

    manifest = target + ("-idf55" if target == "esp32s3" else "-idf")
    config = document(src.blob(f"platform/targets/{manifest}.json"))["config"]
    require(config["board"] == target, "consumer target mismatch")
    env = build_env()
    tools, record = probe({"build": {"config": config, "files": {}}}, env)
    env = native_env(config, out, tools, env)
    commands = [
        [tools["cmake"], "-S", project, "-B", build, "-G", "Ninja", "-DCMAKE_EXPORT_COMPILE_COMMANDS=ON",
         f"-DCMAKE_MAKE_PROGRAM={tools['ninja']}", f"-DIDF_TARGET={target}", f"-DPYTHON={tools['python']}",
         "-DCCACHE_ENABLE=0", f"-DPROJECT_VER={src.layout.version}"],
        [tools["cmake"], "--build", build, "--parallel", str(jobs)],
    ]
    for name, command in zip(("configure.log", "build.log"), commands):
        with (out / name).open("wb") as log:
            subprocess.run(command, env=env, cwd=project, check=True, stdout=log, stderr=subprocess.STDOUT)
    facts = document((build / "project_description.json").read_bytes())
    require(facts["target"] == target and Path(facts["idf_path"]).resolve() == tools["sdk"],
            "wrong SDK or target in project description")
    require("CONFIG_APP_REPRODUCIBLE_BUILD=y" in (project / "sdkconfig").read_text().splitlines(),
            "consumer ignored reproducible defaults")
    units = {}
    for row in document((build / "compile_commands.json").read_bytes()):
        path = (Path(row["directory"]) / row["file"]).resolve()
        require(str(ROOT) + "/" not in row["command"], "checkout path leaked into external compiler command")
        if path.is_relative_to(project):
            key = path.relative_to(project).as_posix()
            require(key in members and digest(path) == sha(members[key]), f"unpackaged consumer input: {key}")
            role = "cxx" if path.suffix == ".cpp" else "cc"
            require(Path(shlex.split(row["command"])[0]).samefile(tools[role]), f"unexpected {role} compiler")
            units[key] = sha(members[key])
        else:
            require(path.is_relative_to(tools["sdk"]) or path.is_relative_to(build), f"external input: {path}")
    require({"xplat_link.c", "link_packet.c", "frame.cpp"} <= {Path(f).name for f in units},
            "missing C or C++ component inputs")
    app = build / "xplat_consumer.elf"
    listing = subprocess.check_output([tools["nm"], "--defined-only", app], env=env, text=True)
    symbols = ["xplat_link_encode", "xplat_link_init", "xplat_link_feed", "app_main"]
    require(set(symbols) <= {line.split()[-1] for line in listing.splitlines() if line.split()},
            "linked ELF lacks component definitions")
    tools["observed"].verify()
    files = ["xplat_consumer.elf", "xplat_consumer.bin", "xplat_consumer.map", "bootloader/bootloader.bin",
             "partition_table/partition-table.bin", "config/sdkconfig.h"]
    # Keep the raw map digest alongside a second comparison with only the two
    # machine-local prefixes replaced. No address or object name is discarded.
    normalized = (build / "xplat_consumer.map").read_bytes()
    for path, alias in ((out, b"/WORK"), (tools["sdk"].parent, b"/SDK")):
        normalized = normalized.replace(str(path).encode() + b"/", alias + b"/")
    result = {"schema": 1, "commit": src.commit, "target": target, "level": "external-idf-build",
              "archive": package.name, "sha256": digest(package), "tools": record, "symbols": symbols,
              "normalized_map_sha256": sha(normalized), "units": units,
              "files": {name: digest(build / name) for name in files}}
    (out / "result.json").write_bytes(encoded(result))
    print(f"{digest(package)}  {package}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--revision", required=True)
    parser.add_argument("--target", choices=("esp32c3", "esp32s3", "esp32"), default="esp32c3")
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--archive", type=Path)
    parser.add_argument("--parallel", type=int, default=2)
    args = parser.parse_args()
    require(args.parallel >= 1, "positive parallelism required")
    out = args.out.resolve()
    build_consumer(clean_source(args.revision, out), out, args.target, args.parallel, args.archive)


if __name__ == "__main__":
    main()
