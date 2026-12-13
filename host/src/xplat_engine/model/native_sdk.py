"""Versioned SDK releases, portable installation records and local runtime layout."""
import os
from pathlib import Path

from xplat_engine.infrastructure.files import encoded, file_hash, require, sha
from xplat_engine.model.manifest import read_object, schema
from xplat_engine.model.sdk_manifest import NativeReleases, read_catalog


IDF_TOOLS = ("xtensa-esp-elf", "riscv32-esp-elf", "qemu-xtensa", "qemu-riscv32", "openocd-esp32",
             "xtensa-esp-elf-gdb", "riscv32-esp-elf-gdb", "esp-rom-elfs")


RELEASES = NativeReleases()


def registry_root():
    override = os.environ.get("XPLAT_SDK_HOME")
    default = Path(os.getenv("XDG_DATA_HOME", str(Path.home() / ".local/share"))) / "xplat/sdks"
    return Path(override or default).resolve()


def release_name(config):
    matches = [name for name, release in read_catalog().items()
               if release["adapter"] == config["framework"] and release["commit"] == config["sdk_commit"]
               and ("board" not in config or config["board"] in release["targets"])]
    require(len(matches) <= 1, f"ambiguous native SDK release {matches}")
    return next(iter(matches), None)


def registration(root, identity):
    # Build locks use only the portable identity hash. A separate digest binds
    # the host-local location before any registered Python or compiler runs.
    digest = sha(encoded(identity))
    location = {"root": str(root), "sha256": digest}
    return {"schema": 2, **location, "identity": identity, "location_sha256": sha(encoded(location))}


def _record(name, release):
    path = registry_root() / (name + ".json")
    require(path.is_file() and not path.is_symlink(), f"{name}: missing or linked SDK registration: {path}")
    record = read_object(path)
    identity = record.get("identity")
    require(isinstance(identity, dict) and identity.get("release") == release and
            record.get("sha256") == sha(encoded(identity)), f"{name}: SDK installation digest or release changed")
    require(record.get("schema") != 1, f"{name}: legacy registration, reinstall under a new XPLAT_SDK_HOME")
    schema(record, {"schema", "root", "identity", "sha256", "location_sha256"}, 2, name)
    require(isinstance(record["root"], str) and Path(record["root"]).is_absolute() and
            record == registration(record["root"], identity), f"{name}: SDK registration location changed")
    root = Path(record["root"])
    require(root.is_dir() and root.resolve() == root, f"{name}: missing or relocated SDK runtime: {root}")
    return record


def installation(name):
    require(name in RELEASES, f"unregistered SDK release {name}")
    record = _record(name, RELEASES[name])
    root = Path(record["root"])
    identity = record["identity"]
    sdk, python = runtime_layout(root, name)
    require(sdk.is_dir() and python.is_file() and all((python.parent / tool).is_file()
            for tool in ("cmake", "ninja")), f"{name}: incomplete registered runtime at {root}")
    require(isinstance(identity.get("toolchains"), dict) and
            identity["toolchains"].keys() == set(RELEASES[name]["targets"]),
            f"{name}: incomplete registered toolchains")
    if "components" in RELEASES[name]:
        source_identity(name, RELEASES[name], root / "modules")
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
    framework, version = read_catalog()[name]["adapter"], name.partition("@")[2]
    sdk_dir = "esp-idf-v" + version if framework == "esp-idf" else "zephyr"
    return root / sdk_dir, root / "venv/bin/python"


def activate(root, name, env):
    sdk, python = runtime_layout(root, name)
    require(sdk.is_dir() and python.is_file(), f"{root}: missing {name} checkout or virtual environment")
    directories = [python.parent]
    if read_catalog()[name]["adapter"] == "esp-idf":
        for tool in IDF_TOOLS:
            binary = root / tool / "bin"
            if binary.is_dir():
                directories.append(binary)
        directories.append(sdk / "tools")
    env["PATH"] = os.pathsep.join([*(str(directory) for directory in directories), env["PATH"]])
    return sdk, python


def source_identity(name, release, root):
    """Hash every installed file against the independently pinned package tree and license."""
    components = release["components"]
    require({path.name for path in root.iterdir()} == components.keys(), f"{name}: component set changed")
    counts = {}
    for key, package in components.items():
        folder = root / key
        require(folder.is_dir() and not folder.is_symlink(), f"{name}: invalid component directory {key}")
        files = {}
        for path in folder.rglob("*"):
            require(not path.is_symlink(), f"{name}: linked SDK input {path}")
            if not path.is_dir():
                require(path.is_file(), f"{name}: invalid SDK file {path}")
                files[path.relative_to(folder).as_posix()] = file_hash(path)
        license_info = package["license"]
        require(files.get(license_info["file"]) == license_info["sha256"], f"{name}/{key}: license changed")
        require(sha(encoded(files)) == package["tree_sha256"], f"{name}/{key}: SDK contents changed")
        counts[key] = len(files)
    return {"name": name, "version": name.partition("@")[2], "release": release, "files": counts}


def source_sdk(name, platform=None):
    """Return the local root separately from the portable identity embedded in a build lock."""
    release = read_catalog(platform).get(name)
    require(release and release["adapter"] == "source", f"unregistered source SDK release {name}")
    record = _record(name, release)
    root = Path(record["root"])
    identity = source_identity(name, release, root)
    require(identity == record["identity"], f"{name}: installed source SDK differs from registration")
    return root, dict(identity, sha256=record["sha256"])
