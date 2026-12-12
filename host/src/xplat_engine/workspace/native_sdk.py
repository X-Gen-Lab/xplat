"""Install and revalidate pinned native SDK runtimes without fetching build dependencies."""
import hashlib
import os
from pathlib import Path
import platform
import shutil
import subprocess
import tempfile

from xplat_engine.backends.native.esp_idf import target_toolchain
from xplat_engine.backends.native.toolchain import probe_runtime
from xplat_engine.infrastructure.files import encoded, file_hash, file_lock, publish, require, sha
from xplat_engine.infrastructure.toolchain import build_env
from xplat_engine.model.native_sdk import RELEASES, activate, installation, registry_root, runtime_layout


def list_sdks():
    return [{"name": name, **release, "installed": (registry_root() / (name + ".json")).is_file()}
            for name, release in RELEASES.items()]


def archive_digest(sdk, commit, env):
    """Bind a canonical Git tar stream, with submodule identities carried by sdk_identity."""
    digest = hashlib.sha256()
    with subprocess.Popen(["git", "-C", sdk, "archive", "--format=tar", commit],
                          env=env, stdout=subprocess.PIPE) as child:
        for block in iter(lambda: child.stdout.read(1024 * 1024), b""):
            digest.update(block)
        require(child.wait() == 0, f"cannot archive SDK commit {commit}")
    return digest.hexdigest()


def observe(name, root):
    release = RELEASES[name]
    framework, version = name.split("@")
    env = dict(build_env(), PIP_NO_INDEX="1", GIT_ALLOW_PROTOCOL="", PYTHONDONTWRITEBYTECODE="1")
    sdk, python = activate(root, name, env)
    require(platform.system() == "Linux" and platform.machine() == "x86_64", "SDK installation requires Linux x86-64")
    require((sdk / ".git").exists(), f"missing Git metadata in {sdk}")
    require((python.parent / "cmake").is_file() and (python.parent / "ninja").is_file(),
            f"{name}: install CMake and Ninja in the prepared Python environment")
    if framework == "esp-idf":
        subprocess.run([python, "-B", sdk / "tools/check_python_dependencies.py",
                        "-c", root / "tools" / release["constraints"],
                        "-r", sdk / "tools/requirements/requirements.core.txt"],
                       check=True, env=env, stdout=subprocess.DEVNULL)
    subprocess.run([python, "-I", "-m", "pip", "check"], env=env, check=True, stdout=subprocess.DEVNULL)
    profiles, fingerprints = {}, {}
    for board in release["targets"]:
        # Several RISC-V targets share exactly the same SDK tool definition and ABI probe.
        # Their target-specific compiler flags are checked against each configured plan.
        profile = sha(encoded(target_toolchain(sdk, board))) if framework == "esp-idf" else board
        if profile not in profiles:
            config = dict(framework=framework, sdk_commit=release["commit"], board=board)
            tools, record = probe_runtime({"build": {"config": config}}, env, sdk, python, root / "tools")
            if framework == "esp-idf":
                require(tools["cc"].resolve().is_relative_to(root) and tools["cxx"].resolve().is_relative_to(root),
                        f"{name}: target {board} needs both compilers inside the prepared runtime")
                require(not any(ref.startswith("-") for ref in record["sdk"]["gitlinks"]),
                        f"{name}: initialize IDF submodules before installing")
            tools["observed"].verify()
            profiles[profile] = record
        fingerprints[board] = sha(encoded(profiles[profile]))
    base = next(iter(profiles.values()))
    compilers = {key: {name: record[name] for name in ("cc", "cxx", "ld", "compiler_programs", "sdk_toolchain")
                       if name in record} for key, record in profiles.items()}
    return {
        "release": release, "version": version, "framework": framework,
        "host": [platform.system(), platform.machine()], "sdk": base["sdk"],
        "git_archive_sha256": archive_digest(sdk, release["commit"], env),
        "license": {"spdx": "Apache-2.0", "file": "LICENSE", "sha256": file_hash(sdk / "LICENSE")},
        "qualification": "installed only; target build, execution and distribution require separate evidence",
        "configuration": "native CMake with GNU tools, offline dependencies and a clean pinned Git checkout",
        "python": base["python"], "python_distributions": base["python_distributions"],
        "cmake": base["cmake"], "ninja": base["ninja"], "compilers": compilers, "toolchains": fingerprints,
    }


def copy_runtime(source, root, name):
    sdk, python = runtime_layout(source, name)
    parts = [sdk.name, "venv"]
    if name.startswith("esp-idf@"):
        parts += ["tools", "esp-rom-elfs", "xtensa-esp-elf", "riscv32-esp-elf", "qemu-xtensa", "qemu-riscv32",
                  "openocd-esp32", "xtensa-esp-elf-gdb", "riscv32-esp-elf-gdb"]
    for part in parts:
        if (source / part).is_dir():
            shutil.copytree(source / part, root / part, symlinks=True, ignore=shutil.ignore_patterns("__pycache__"))
    # The SDK Python executable is a symlink to the host interpreter. Relocate its local pip entry points.
    old = os.fsencode(python.parent.parent)
    new = os.fsencode(root / "venv")
    for path in [root / "venv/pyvenv.cfg", *(root / "venv/bin").iterdir()]:
        if path.is_symlink() or not path.is_file():
            continue
        with path.open("rb") as stream:
            if path.name != "pyvenv.cfg" and not path.name.startswith("activate") and stream.read(2) != b"#!":
                continue
        path.write_bytes(path.read_bytes().replace(old, new))


def install(name, source, in_place=False):
    """Publish the record last. An incomplete copy is never selected by a build."""
    require(name in RELEASES, f"unknown SDK release {name}")
    source = source.resolve()
    home = registry_root()
    require(source.is_dir() and not home.is_relative_to(source), "select a prepared SDK outside the registry")
    require((source / "venv/bin/python").is_file(), f"{name}: missing prepared venv at {source}")
    home.mkdir(parents=True, exist_ok=True)
    dest = home / (name + ".json")
    with file_lock(home / ("." + name + ".lock")):
        require(not dest.exists(), f"{name} is already installed in {home}. Use sdk inspect to verify it")
        root = source if in_place else Path(tempfile.mkdtemp(prefix=name + "-", dir=home))
        try:
            if not in_place:
                copy_runtime(source, root, name)
            identity = observe(name, root)
            document = dict(schema=1, root=str(root), identity=identity, sha256=sha(encoded(identity)))
            publish(dest, encoded(document))
            return {"name": name, "root": str(root), "sha256": document["sha256"]}
        except BaseException:
            if not in_place and not dest.exists():
                shutil.rmtree(root)
            raise


def inspect(name):
    document = installation(name)
    current = observe(name, Path(document["root"]))
    require(current == document["identity"], f"{name}: installed SDK or toolchain differs from registration")
    return document
