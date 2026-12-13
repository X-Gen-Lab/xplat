"""Install and revalidate pinned native SDK runtimes without fetching build dependencies."""
import hashlib
from importlib import metadata
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import tempfile

from xplat_engine.backends.native.environment import python_layout
from xplat_engine.backends.native.esp_idf import target_toolchain
from xplat_engine.backends.native.toolchain import probe_runtime
from xplat_engine.infrastructure.files import encoded, file_hash, file_lock, publish, require, sha
from xplat_engine.infrastructure.tool_inputs import ToolFiles
from xplat_engine.infrastructure.toolchain import build_env
from xplat_engine.model.native_sdk import (
    IDF_TOOLS, RELEASES, activate, installation, registration, registry_root, runtime_layout, source_sdk,
)
from xplat_engine.model.sdk_manifest import read_catalog
from xplat_engine.workspace.sdk_sources import install_sources, prepare_sources


def list_sdks():
    """Read registration envelopes without running tools. Inspection probes the runtime."""
    entries = []
    for name, release in read_catalog().items():
        row = {"name": name, **release, "installed": False, "status": "absent"}
        if os.path.lexists(registry_root() / (name + ".json")):
            try:
                record = inspect(name) if release["adapter"] == "source" else installation(name)
            except (OSError, ValueError) as error:
                row.update(status="invalid", error=str(error))
            else:
                row.update(status="registered", installed=True, identity_sha256=record["sha256"])
        entries.append(row)
    return entries


def archive_digest(sdk, commit, env):
    """Bind a canonical Git tar stream, with submodule identities carried by sdk_identity."""
    digest = hashlib.sha256()
    with subprocess.Popen(["git", "-C", sdk, "archive", "--format=tar", commit],
                          env=env, stdout=subprocess.PIPE) as child:
        for block in iter(lambda: child.stdout.read(1024 * 1024), b""):
            digest.update(block)
        require(child.wait() == 0, f"cannot archive SDK commit {commit}")
    return digest.hexdigest()


def python_licenses(python, env, packages):
    """Preserve the distribution's own declaration. Classifiers are not SPDX expressions."""
    paths, _, _ = python_layout(python, env)
    licenses = []
    for dist in metadata.distributions(path=paths):
        meta = dist.metadata
        classifiers = [entry for entry in meta.get_all("Classifier", []) if entry.startswith("License ::")]
        licenses.append({"distribution": dist.name, "version": dist.version,
                         "expression": meta.get("License-Expression"), "license": meta.get("License"),
                         "classifiers": sorted(classifiers), "files": sorted(meta.get_all("License-File", []))})

    def key(entry):
        return entry["distribution"], entry["version"]

    require(sorted(map(key, licenses)) == sorted(map(key, packages)),
            "SDK Python installation changed while reading licenses")
    return sorted(licenses, key=key)


def idf_tools(root, sdk, env):
    """Read installed ESP-IDF release tools, including optional debuggers and QEMU assets."""
    observed = ToolFiles(env)
    records = {}
    manifest = json.loads((sdk / "tools/tools.json").read_bytes())
    for tool in manifest["tools"]:
        name = tool["name"]
        if name not in IDF_TOOLS or not (root / name).is_dir():
            continue
        release, = (item for item in tool["versions"] if item["status"] == "recommended")
        package = release["any"] if name == "esp-rom-elfs" else release["linux-amd64"]
        item = records[name] = {"recommended": release["name"], "license": tool["license"], "archive": package}
        if name == "esp-rom-elfs":
            item["files"] = {p.name: observed.digest(p) for p in sorted((root / name).glob("*.elf"))}
            require(item["files"], "missing installed ROM ELF inputs")
            continue
        executable, *args = tool["version_cmd"]
        program = root / name / "bin" / executable
        item["program"] = observed.program(program)
        output = subprocess.check_output([program, *args], env=env, text=True, stderr=subprocess.STDOUT, timeout=30)
        match = re.search(tool["version_regex"], output)
        require(match and match[1] == release["name"], f"{name}: installed tool differs from SDK recommendation")
        item["version"] = match[1]
        if name.endswith("-gdb") or name == "openocd-esp32":
            patterns = ("bin/*-gdb*", "lib/xtensa_*.so") if name.endswith("-gdb") else ("share/openocd/scripts/**/*",)
            item["files"] = {p.relative_to(root / name).as_posix(): observed.digest(p)
                             for pattern in patterns for p in sorted((root / name).glob(pattern)) if p.is_file()}
            require(item["files"], f"missing installed support files: {name}")
        if name.startswith("qemu-"):
            item["roms"] = {p.name: observed.digest(p) for p in sorted((root / name).rglob("esp*rom*.bin"))}
    observed.verify()
    return records


def check_python_dependencies(python, env, sdk, constraints=None):
    # pip resolves user directories even in offline mode. A numeric container UID may have no home.
    with tempfile.TemporaryDirectory(prefix="xplat-sdk-check-") as home:
        probe = dict(env, HOME=home, PIP_CONFIG_FILE=os.devnull, PIP_NO_CACHE_DIR="1")
        if constraints is not None:
            subprocess.run([python, "-B", sdk / "tools/check_python_dependencies.py", "-c", constraints,
                            "-r", sdk / "tools/requirements/requirements.core.txt"],
                           check=True, env=probe, stdout=subprocess.DEVNULL)
        subprocess.run([python, "-I", "-m", "pip", "check"], env=probe, check=True, stdout=subprocess.DEVNULL)


def observe(name, root):
    release = RELEASES[name]
    framework, version = read_catalog()[name]["adapter"], name.partition("@")[2]
    env = dict(build_env(), PIP_NO_INDEX="1", GIT_ALLOW_PROTOCOL="", PYTHONDONTWRITEBYTECODE="1")
    sdk, python = activate(root, name, env)
    require(platform.system() == "Linux" and platform.machine() == "x86_64", "SDK installation requires Linux x86-64")
    require((sdk / ".git").exists(), f"missing Git metadata in {sdk}")
    require((python.parent / "cmake").is_file() and (python.parent / "ninja").is_file(),
            f"{name}: install CMake and Ninja in the prepared Python environment")
    profiles, fingerprints = {}, {}
    observed = ToolFiles(env)
    for board in release["targets"]:
        # Several RISC-V targets share exactly the same SDK tool definition and ABI probe.
        # Their target-specific compiler flags are checked against each configured plan.
        profile = sha(encoded(target_toolchain(sdk, board))) if framework == "esp-idf" else board
        if profile not in profiles:
            config = dict(framework=framework, sdk_commit=release["commit"], board=board)
            tools, record = probe_runtime({"build": {"config": config}}, env, sdk, python, root / "tools",
                                          observed=observed)
            if framework == "esp-idf":
                require(tools["cc"].resolve().is_relative_to(root) and tools["cxx"].resolve().is_relative_to(root),
                        f"{name}: target {board} needs both compilers inside the prepared runtime")
                require(not any(ref.startswith("-") for ref in record["sdk"]["gitlinks"]),
                        f"{name}: initialize IDF submodules before installing")
            profiles[profile] = record
        fingerprints[board] = sha(encoded(profiles[profile]))
    constraints = root / "tools" / release["constraints"] if framework == "esp-idf" else None
    check_python_dependencies(python, env, sdk, constraints)
    base = next(iter(profiles.values()))
    compilers = {key: {name: record[name] for name in ("cc", "cxx", "ld", "compiler_programs", "sdk_toolchain")
                       if name in record} for key, record in profiles.items()}
    result = {
        "release": release, "version": version, "framework": framework,
        "host": [platform.system(), platform.machine()], "sdk": base["sdk"],
        "git_archive_sha256": archive_digest(sdk, release["commit"], env),
        "license": {"spdx": "Apache-2.0", "file": "LICENSE", "sha256": file_hash(sdk / "LICENSE")},
        "qualification": "installed only; target build, execution and distribution require separate evidence",
        "configuration": "native CMake with GNU tools, offline dependencies and a clean pinned Git checkout",
        "python": base["python"], "python_distributions": base["python_distributions"],
        "python_licenses": python_licenses(python, env, base["python_distributions"]),
        "sdk_tools": idf_tools(root, sdk, env) if framework == "esp-idf" else {},
        "cmake": base["cmake"], "ninja": base["ninja"], "compilers": compilers, "toolchains": fingerprints,
    }
    observed.verify()
    return result


def copy_runtime(source, root, name):
    sdk, python = runtime_layout(source, name)
    parts = [sdk.name, "venv"]
    if read_catalog()[name]["adapter"] == "esp-idf":
        parts += ["tools", *IDF_TOOLS]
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


def install(name, source=None, in_place=False, *, cache=None, offline=False, repair=False):
    """Publish the record last. An incomplete copy is never selected by a build."""
    release = read_catalog().get(name)
    require(release, f"unknown SDK release {name}")
    if release["adapter"] == "source":
        require(source is None and not in_place, f"{name}: use --cache for pinned source archives")
        return install_sources(name, release, cache, offline=offline, repair=repair)
    require(source is not None, f"{name}: use --from with a prepared SDK runtime")
    if "components" in release:
        require(not in_place, f"{name}: native modules require a copied runtime")
    else:
        require(not (cache or offline or repair), f"{name}: use --from with a prepared SDK runtime")
    source = source.resolve()
    home = registry_root()
    require(source.is_dir() and not home.is_relative_to(source), "select a prepared SDK outside the registry")
    require((source / "venv/bin/python").is_file(), f"{name}: missing prepared venv at {source}")
    home.mkdir(parents=True, exist_ok=True)
    dest = home / (name + ".json")
    with file_lock(home / ("." + name + ".lock")):
        require(not os.path.lexists(dest) or repair, f"{name} is already installed in {home}. Use sdk verify")
        root = source if in_place else Path(tempfile.mkdtemp(prefix=name + "-", dir=home))
        document = None
        try:
            if "components" in release:
                prepare_sources(release, root / "modules", cache, offline=offline, repair=repair)
            if not in_place:
                copy_runtime(source, root, name)
            identity = observe(name, root)
            document = registration(root, identity)
            publish(dest, encoded(document))
            return {"name": name, "root": str(root), "sha256": document["sha256"]}
        except BaseException:
            if not in_place and (document is None or not dest.is_file() or dest.read_bytes() != encoded(document)):
                shutil.rmtree(root)
            raise


def inspect(name):
    release = read_catalog().get(name)
    require(release, f"unknown SDK release {name}")
    if release["adapter"] == "source":
        root, identity = source_sdk(name)
        identity.pop("sha256")
        return registration(root, identity)
    document = installation(name)
    current = observe(name, Path(document["root"]))
    require(current == document["identity"], f"{name}: installed SDK or toolchain differs from registration")
    return document
