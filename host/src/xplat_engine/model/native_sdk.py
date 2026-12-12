"""Versioned SDK releases, portable installation records and local runtime layout."""
import os
from pathlib import Path

from xplat_engine.infrastructure.files import encoded, require, sha
from xplat_engine.model.manifest import read_object, schema


IDF_TOOLS = ("xtensa-esp-elf", "riscv32-esp-elf", "qemu-xtensa", "qemu-riscv32", "openocd-esp32",
             "xtensa-esp-elf-gdb", "riscv32-esp-elf-gdb", "esp-rom-elfs")


RELEASES = {
    "esp-idf@5.4.2": {
        "commit": "f5c3654a1c2d2a01f7f67def7a0dc48e691f63c0",
        "source": "https://github.com/espressif/esp-idf/releases/download/v5.4.2/esp-idf-v5.4.2.zip",
        "sha256": "5fd4eb083a8a5007af4ea28bd04f0d595c9d310b86ad4321d9dd72fbaac2bcd2",
        "constraints": "espidf.constraints.v5.4.txt",
        "constraints_sha256": "967336ab795c9a0acd638788edd851436cdcf5135d35dad49cadb3f4f53a5880",
        "targets": ["esp32s3"],
    },
    "esp-idf@5.5.6": {
        "commit": "880a203ae603d08a94d06aa01e0d6761958e5e9e",
        "source": "https://github.com/espressif/esp-idf/releases/download/v5.5.6/esp-idf-v5.5.6.zip",
        "sha256": "d6c08f2bd7f0875c46c65cb5a34f83337bea092c9b0337405f62d1923ed73ddb",
        "constraints": "espidf.constraints.v5.5.txt",
        "constraints_sha256": "37f5a6814195f23c3b0d802921857a2e30d9981783b7ce5b906b0a9ba5d5a253",
        "targets": ["esp32", "esp32s3", "esp32c3", "esp32c6", "esp32s2", "esp32c2", "esp32h2", "esp32c5", "esp32p4"],
    },
    "zephyr@4.2.0": {
        "commit": "413b789deb391d3a37d06b463288a5fe765ee57e",
        "source": "https://github.com/zephyrproject-rtos/zephyr.git",
        "targets": ["native_sim/native/64"],
    },
}


def registry_root():
    override = os.environ.get("XPLAT_SDK_HOME")
    default = Path(os.getenv("XDG_DATA_HOME", str(Path.home() / ".local/share"))) / "xplat/sdks"
    return Path(override or default).resolve()


def release_name(config):
    for name, release in RELEASES.items():
        if name.split("@")[0] == config["framework"] and release["commit"] == config["sdk_commit"]:
            return name
    return None


def registration(root, identity):
    # Build locks use only the portable identity hash. A separate digest binds
    # the host-local location before any registered Python or compiler runs.
    digest = sha(encoded(identity))
    location = {"root": str(root), "sha256": digest}
    return {"schema": 2, **location, "identity": identity, "location_sha256": sha(encoded(location))}


def installation(name):
    require(name in RELEASES, f"unregistered SDK release {name}")
    path = registry_root() / (name + ".json")
    require(path.is_file() and not path.is_symlink(), f"{name}: missing or linked SDK registration: {path}")
    record = read_object(path)
    identity = record.get("identity")
    require(isinstance(identity, dict) and identity.get("release") == RELEASES[name] and
            record.get("sha256") == sha(encoded(identity)), f"{name}: SDK installation digest or release changed")
    require(record.get("schema") != 1, f"{name}: legacy registration, reinstall under a new XPLAT_SDK_HOME")
    schema(record, {"schema", "root", "identity", "sha256", "location_sha256"}, 2, name)
    require(isinstance(record["root"], str) and Path(record["root"]).is_absolute() and
            record == registration(record["root"], identity), f"{name}: SDK registration location changed")
    root = Path(record["root"])
    require(root.is_dir() and root.resolve() == root, f"{name}: missing or relocated SDK runtime: {root}")
    sdk, python = runtime_layout(root, name)
    require(sdk.is_dir() and python.is_file() and all((python.parent / tool).is_file()
            for tool in ("cmake", "ninja")), f"{name}: incomplete registered runtime at {root}")
    require(isinstance(identity.get("toolchains"), dict) and
            identity["toolchains"].keys() == set(RELEASES[name]["targets"]),
            f"{name}: incomplete registered toolchains")
    return record


def installation_for(config):
    name = release_name(config)
    if not os.environ.get("XPLAT_SDK_HOME") and not (name and os.path.lexists(registry_root() / (name + ".json"))):
        return None  # An explicitly activated vendor environment can be used without a registry.
    require(name and (registry_root() / (name + ".json")).is_file(),
            f"missing registered {config['framework']} SDK commit {config['sdk_commit']} in {registry_root()}")
    require(config["board"] in RELEASES[name]["targets"], f"{name}: unregistered SDK target {config['board']}")
    return installation(name)


def runtime_layout(root, name):
    """Return the trusted prepared runtime paths. Never evaluate a shell activation file."""
    framework, version = name.split("@")
    sdk_dir = "esp-idf-v" + version if framework == "esp-idf" else "zephyr"
    return root / sdk_dir, root / "venv/bin/python"


def activate(root, name, env):
    sdk, python = runtime_layout(root, name)
    require(sdk.is_dir() and python.is_file(), f"{root}: missing {name} checkout or virtual environment")
    directories = [python.parent]
    if name.startswith("esp-idf@"):
        for tool in IDF_TOOLS:
            binary = root / tool / "bin"
            if binary.is_dir():
                directories.append(binary)
        directories.append(sdk / "tools")
    env["PATH"] = os.pathsep.join([*(str(directory) for directory in directories), env["PATH"]])
    return sdk, python
