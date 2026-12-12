"""Cache ESP-IDF 5.5.6 inputs online, then restore a Linux x86-64 runtime without downloads."""
import argparse
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tempfile
from urllib.parse import urlsplit
import zipfile


HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2] / "host/src"))
from xplat_engine.infrastructure.files import file_hash, require
from xplat_engine.model.native_sdk import IDF_TOOLS, RELEASES


RELEASE = RELEASES["esp-idf@5.5.6"]
SDK_DIR = Path(RELEASE["source"]).stem
BUILDER = HERE / "wheel-build-python312-ubuntu24.txt"
LOCKS = [HERE / "esp-idf-python312-ubuntu24.txt", HERE / "esp-idf55-extra-python312-linux.txt"]
PYTHON_INPUTS = HERE / "native-python-inputs.py"


def archive(cache, url, digest, online):
    uri = urlsplit(url)
    require(uri.scheme == "https" and uri.hostname in {"github.com", "dl.espressif.com"}, f"invalid SDK origin {url}")
    dest = cache / Path(uri.path).name
    if online and not dest.exists():
        with tempfile.TemporaryDirectory(dir=cache) as tmp:
            draft = Path(tmp) / dest.name
            subprocess.run(["curl", "-fsSL", "--retry", "3", "--proto", "=https", "--proto-redir", "=https",
                            url, "-o", draft], check=True)
            require(file_hash(draft) == digest, f"download digest mismatch for {url}")
            draft.rename(dest)
    else:
        require(dest.is_file() and file_hash(dest) == digest, f"missing or changed offline SDK input {dest}")
    return dest


def cache_inputs(cache, online):
    cache.mkdir(parents=True, exist_ok=True)
    sdk = archive(cache, RELEASE["source"], RELEASE["sha256"], online)
    url = "https://dl.espressif.com/dl/esp-idf/" + RELEASE["constraints"]
    constraints = archive(cache, url, RELEASE["constraints_sha256"], online)
    with zipfile.ZipFile(sdk) as source:
        manifest = json.loads(source.read(SDK_DIR + "/tools/tools.json"))
    tools = {}
    for tool in manifest["tools"]:
        if tool["name"] in IDF_TOOLS:
            release, = (item for item in tool["versions"] if item["status"] == "recommended")
            package = release["any"] if tool["name"] == "esp-rom-elfs" else release["linux-amd64"]
            tools[tool["name"]] = archive(cache, package["url"], package["sha256"], online)
    require(set(tools) == set(IDF_TOOLS), "incomplete IDF tool manifest")
    env = dict(os.environ)
    if not online:
        env.update(PIP_NO_INDEX="1", PIP_FIND_LINKS="")
    subprocess.run([sys.executable, "-I", PYTHON_INPUTS, "--cache", cache, BUILDER, *LOCKS], env=env, check=True)
    return sdk, constraints, tools


def python_environment(cache, runtime):
    """Build the esptool source archive in the pinned helper environment, then verify the installed set."""
    env = dict(os.environ, PIP_NO_INDEX="1", PIP_CONFIG_FILE=os.devnull, PIP_NO_CACHE_DIR="1",
               PIP_DISABLE_PIP_VERSION_CHECK="1", PYTHONHASHSEED="0", SOURCE_DATE_EPOCH="315532800")
    env.pop("PIP_FIND_LINKS", None)
    lock = runtime / "python-inputs.txt"
    lock.write_text("".join(path.read_text() for path in LOCKS))
    wheels = runtime / "wheels"
    wheels.mkdir()
    target = runtime / "venv"
    python = target / "bin/python"
    with tempfile.TemporaryDirectory(dir=runtime) as work:
        builder = Path(work) / "builder"
        subprocess.run([sys.executable, "-m", "venv", builder], env=env, check=True)
        subprocess.run([sys.executable, "-m", "venv", target], env=env, check=True)
        pip = [builder / "bin/python", "-I", "-m", "pip"]
        inputs = ["--no-deps", "--require-hashes", "--find-links", cache]
        subprocess.run([*pip, "install", "-q", *inputs, "--only-binary=:all:", "-r", BUILDER], env=env, check=True)
        subprocess.run([*pip, "wheel", "-q", *inputs, "--no-build-isolation", "-r", lock, "-w", wheels],
                       env=env, check=True)
        versions = [line.split()[0] for line in lock.read_text().splitlines() if line and not line.startswith("#")]
        subprocess.run([*pip, "--python", python, "install", "-q", "--find-links", wheels, "--only-binary=:all:",
                        "--no-compile", "--no-deps", "--force-reinstall", *versions], env=env, check=True)
    subprocess.run([python, "-I", PYTHON_INPUTS, "--verify-installed", lock], env=env, check=True)
    subprocess.run([python, "-I", "-m", "pip", "check"], env=env, check=True)
    (runtime / "wheel-sha256.json").write_text(json.dumps(
        {p.name: file_hash(p) for p in sorted(wheels.glob("*.whl"))}, indent=2) + "\n")


def restore(cache, runtime, sdk_zip, constraints, tools):
    require(sys.version_info[:2] == (3, 12) and platform.system() == "Linux" and platform.machine() == "x86_64",
            "use CPython 3.12 on Linux x86-64 to restore these archives")
    runtime.mkdir(parents=True)
    try:
        _extract(cache, runtime, sdk_zip, constraints, tools)
    except BaseException:
        # Installed Python entry points embed the final path. Clean up only the
        # directory we created so a retry never selects a half-restored runtime.
        shutil.rmtree(runtime)
        raise


def _extract(cache, runtime, sdk_zip, constraints, tools):
    sdk = runtime / SDK_DIR
    subprocess.run(["unzip", "-q", sdk_zip, "-d", runtime], check=True)
    revision = subprocess.check_output(["git", "-C", sdk, "rev-parse", "HEAD"], text=True).strip()
    require(revision == RELEASE["commit"], f"unexpected ESP-IDF commit {revision}")
    (runtime / "tools").mkdir()
    shutil.copyfile(constraints, runtime / "tools" / constraints.name)
    for name, entry in tools.items():
        dest = runtime / name
        dest.mkdir()
        strip = [] if name == "esp-rom-elfs" else ["--strip-components=1"]
        subprocess.run(["tar", "-xf", entry, *strip, "-C", dest], check=True)
    python_environment(cache, runtime)
    subprocess.run([runtime / "venv/bin/python", "-B", sdk / "tools/check_python_dependencies.py",
                    "-c", runtime / "tools" / constraints.name, "-r", sdk / "tools/requirements/requirements.core.txt"],
                   check=True)
    print(f"Offline runtime verified at {runtime}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    for name in ("fetch", "restore"):
        command = commands.add_parser(name, help="download missing inputs" if name == "fetch" else "verify and extract")
        command.add_argument("--cache", type=Path, required=True)
        if name == "restore":
            command.add_argument("--runtime", type=Path, required=True, help="new directory on this host")
    args = parser.parse_args()
    try:
        cache = args.cache.resolve()
        inputs = cache_inputs(cache, args.action == "fetch")
        if args.action == "restore":
            restore(cache, args.runtime.resolve(), *inputs)
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        parser.exit(1, f"IDF bootstrap failed: {exc}\n")


if __name__ == "__main__":
    main()
