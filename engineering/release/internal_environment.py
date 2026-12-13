"""Capture actual offline inputs for a new internal candidate. No binary redistribution."""
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import zlib

from engineering.release.rc_inventory import require
from engineering.release.release_layout import PACKAGING_LOCK
from engineering.release.release_sbom import sha
from xplat_engine.infrastructure.files import encoded, file_hash


CONTEXT = dict(LC_ALL="C.UTF-8", TZ="UTC", PYTHONHASHSEED="0", PYTHONDONTWRITEBYTECODE="1",
               PYTHONNOUSERSITE="1", PIP_NO_INDEX="1")
HOST_PACKAGES = ("bash", "binutils", "binutils-x86-64-linux-gnu", "coreutils", "cpp-11", "gcc-11",
                 "git", "gzip", "libc6", "libc6-dev", "libgcc-11-dev", "libstdc++6", "linux-libc-dev",
                 "make", "tar", "zlib1g")
DOC_PACKAGES = ("pandoc", "pandoc-data", "python3", "python3.12", "libc6", "zlib1g")
TOOLS = ("cc", "gcc", "as", "ld", "ar", "nm", "objdump", "readelf", "git", "gzip", "tar", "make",
         "unzip", "python3", "renode", "arm-none-eabi-gcc", "arm-none-eabi-ld", "arm-none-eabi-objcopy")


def package_versions(names, root=Path("/")):
    output = subprocess.check_output(["dpkg-query", "--admindir=" + str(root / "var/lib/dpkg"),
                                      "-W", "-f=${Package}\\t${Version}\\t${Architecture}\\n", *names], text=True)
    records = {k: dict(version=v, architecture=a) for k, v, a in (line.split("\t") for line in output.splitlines())}
    require(set(records) == set(names), "incomplete operating system package set")
    return records


def inventory(root):
    """Regular inputs, including file symlinks. Runtime bytecode and cache locks are transient."""
    records = {}
    for item in sorted(root.rglob("*")):
        if item.is_file() and "__pycache__" not in item.parts and not item.name.endswith((".pyc", ".lock")):
            records[item.relative_to(root).as_posix()] = file_hash(item)
    require(records, f"empty restoration input: {root.name}")
    return records


def command(name):
    selected = shutil.which(name)
    require(selected is not None, "missing candidate command: " + name)
    return Path(selected)


def header_search():
    """The GNU input lock uses the actual search index, including empty system roots."""
    process = subprocess.run(["gcc", "-E", "-v", "-x", "c", "-"], input="", text=True,
                             check=True, capture_output=True)
    paths = process.stderr.partition("#include <...> search starts here:")[2].partition("End of search list.")[0]
    result = [line.strip() for line in paths.splitlines() if line.strip()]
    require(result and all(Path(p).is_dir() for p in result), "unknown host header search path")
    return result


def environment(src, inputs, interpreter):
    """No workspace paths, build times, home directories or private keys in the candidate."""
    for name, value in CONTEXT.items():
        require(os.environ.get(name) == value, f"candidate environment requires {name}={value}")
    require(os.environ.get("SOURCE_DATE_EPOCH") == str(src.epoch), "wrong source epoch")
    arm = command("arm-none-eabi-gcc").resolve().parents[1]
    noble = inputs / "noble"
    tools = {name: file_hash(command(name)) for name in TOOLS}
    require(tools["python3"] == file_hash(Path(sys.executable)) == file_hash(interpreter), "Python runtime mismatch")
    require(tools["cc"] == tools["gcc"], "Host CC and GCC differ")
    caches = {key: inventory(inputs / key) for key in ("cache", "robot-cache", "idf5.5.6-cache")}
    wheels = {}
    for line in src.blob(PACKAGING_LOCK).decode().splitlines():
        if line and not line.startswith("#"):
            wheels[line.split()[-1].rsplit("/", 1)[1]] = line.split("--hash=sha256:")[1].split()[0]
    # A prepared venv must have been populated from exactly the pinned wheel set.
    require(wheels == inventory(interpreter.parents[2] / "pincache"), "missing or changed packaging wheels")
    caches["packaging"] = wheels
    roots = {"gnu-arm": arm, "cpython": Path(sys.base_prefix), "python-environment": Path(sys.prefix),
             "renode": command("renode").parent, "support-libraries": inputs / "dev-tools/usr-local/usr/lib/x86_64-linux-gnu",
             "station-tools": inputs / "tools/usr", "pandoc-data": noble / "usr/share/pandoc",
             "doc-fonts": noble / "usr/share/fonts", "fontconfig": noble / "usr/share/fontconfig"}
    index = {name: inventory(root) for name, root in roots.items()}
    # Resolve absolute symlink *names* inside the documentation root, never on the Host.
    config = noble / "etc/fonts"
    index["doc-font-config"] = {file.relative_to(config).as_posix():
                                 "link:" + os.readlink(file) if file.is_symlink() else file_hash(file)
                                 for file in sorted(config.rglob("*")) if file.is_symlink() or file.is_file()}
    require("fonts.conf" in index["doc-font-config"], "missing documentation font configuration")
    # Renode's serial sinks can leave rotating captures next to the executable.
    index["renode"] = {name: value for name, value in index["renode"].items()
                       if not re.fullmatch(r"(serial|uart)\.bin(\.\d+)?", name)}
    components = {name: sha(encoded(items)) for name, items in index.items()}
    fixed = {name: file_hash(inputs / name) for name in ("libs/cache", "renode.tar.gz",
             "ubuntu-noble-oci-amd64-root.tar.gz", "noble/usr/bin/pandoc", "noble/usr/bin/python3")}
    return dict(format="xplat-internal-environment-v1", revision=src.commit,
                source_date_epoch=src.epoch, environment=CONTEXT, commands=tools,
                host=package_versions(HOST_PACKAGES), header_search=header_search(),
                documentation=package_versions(DOC_PACKAGES, noble),
                python=sys.version, zlib=zlib.ZLIB_RUNTIME_VERSION, inputs=fixed, caches=caches,
                files=index, trees=components, arm_install=arm.name, public_distribution="BLOCKED")


def verify_environment(observed, expected):
    require(isinstance(expected, dict), "missing environment lock")
    changed = sorted(key for key in observed.keys() | expected.keys() if observed.get(key) != expected.get(key))
    require(not changed and observed == expected, "different build environment: " + ", ".join(changed))


def verify_tools(frozen, tools):
    """Reject an old image built by a different Host or Arm compiler."""
    if "gcc" in tools:
        prefix = "arm-none-eabi-" if tools["compiler_target"] == "arm-none-eabi" else ""
        for key in ("gcc", "ld", "objcopy"):
            role = prefix + key
            if role in frozen["commands"]:
                require(tools[key]["sha256"] == frozen["commands"][role], "different product tool: " + role)
        if prefix:
            require(tools["executor"]["sha256"] == frozen["commands"]["renode"], "different Renode runtime")
        require(tools["python"]["sha256"] == frozen["commands"]["python3"], "different image Python")
