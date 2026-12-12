"""Collect pinned native SDK inputs online, then restore Linux x86-64 runtimes offline."""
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
from xplat_engine.workspace.native_sdk import archive_digest
from xplat_engine.workspace.sdk_sources import cache_sources


DEFAULT = "esp-idf@5.5.6"
ZEPHYR_TREE = "542ee6f2dbc91bf87b1cc7137b25e4726100410768694bfe4f03ef660eb5f29f"
BUILDER = HERE / "wheel-build-python312-ubuntu24.txt"
LOCKS = {
    DEFAULT: [HERE / "esp-idf-python312-ubuntu24.txt", HERE / "esp-idf55-extra-python312-linux.txt"],
    "esp-idf@5.4.2": [HERE / "esp-idf-python312-ubuntu24.txt"],
    "zephyr@4.2.0": [HERE / "zephyr-python312-ubuntu24.txt"],
}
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


def idf_inputs(cache, online, name):
    release = RELEASES[name]
    sdk = archive(cache, release["source"], release["sha256"], online)
    url = "https://dl.espressif.com/dl/esp-idf/" + release["constraints"]
    constraints = archive(cache, url, release["constraints_sha256"], online)
    with zipfile.ZipFile(sdk) as source:
        manifest = json.loads(source.read(sdk.stem + "/tools/tools.json"))
    tools = {}
    baseline = json.loads((HERE / "esp-idf-tools.json").read_bytes()) if name == "esp-idf@5.4.2" else {}
    expected = set(baseline or IDF_TOOLS)
    for tool in manifest["tools"]:
        key = tool["name"]
        if key in expected:
            recommended, = (item for item in tool["versions"] if item["status"] == "recommended")
            package = recommended["any"] if key == "esp-rom-elfs" else recommended["linux-amd64"]
            if baseline:
                require(all(package[k] == baseline[key][k] for k in ("url", "sha256")),
                        f"{name}: tool lock differs from SDK: {key}")
            tools[key] = archive(cache, package["url"], package["sha256"], online)
    require(set(tools) == expected, "incomplete IDF tool manifest")
    return sdk, constraints, tools


def zephyr_inputs(cache, online, name):
    release = RELEASES[name]
    sdk = cache / "zephyr.git"
    if online and not sdk.exists():
        with tempfile.TemporaryDirectory(dir=cache) as draft:
            repo = Path(draft) / sdk.name
            subprocess.run(["git", "init", "-q", "--bare", "--initial-branch=xplat", repo], check=True)
            subprocess.run(["git", "-C", repo, "fetch", "--no-tags", "--depth=1", release["source"],
                            release["commit"] + ":refs/heads/xplat"], check=True)
            check_zephyr(repo, release)
            repo.rename(sdk)
    else:
        check_zephyr(sdk, release)
    return sdk, None, {}


def check_zephyr(repo, release):
    require(repo.is_dir() and not repo.is_symlink(), f"missing or changed offline SDK input {repo}")
    env = dict(PATH=os.environ["PATH"], LC_ALL="C", GIT_ALLOW_PROTOCOL="", GIT_NO_REPLACE_OBJECTS="1")
    commit = subprocess.check_output(["git", "-C", repo, "rev-parse", "refs/heads/xplat"], env=env, text=True)
    require(commit.strip() == release["commit"], "wrong Zephyr Git cache commit")
    subprocess.run(["git", "-C", repo, "fsck", "--strict", "--no-progress"], check=True, env=env)
    require(archive_digest(repo, release["commit"], env) == ZEPHYR_TREE, "unexpected Zephyr source archive")


def cache_inputs(cache, online, name=DEFAULT):
    if online:
        cache.mkdir(parents=True, exist_ok=True)
    fetch = idf_inputs if name.startswith("esp-idf@") else zephyr_inputs
    inputs = fetch(cache, online, name)
    release = RELEASES[name]
    if "components" in release:
        cache_sources(release, cache, offline=not online, repair=False)
        name = release["runtime"]
    env = dict(os.environ)
    if not online:
        env.update(PIP_NO_INDEX="1", PIP_FIND_LINKS="")
    subprocess.run([sys.executable, "-I", PYTHON_INPUTS, "--cache", cache, BUILDER, *LOCKS[name]], env=env, check=True)
    return inputs


def python_environment(cache, runtime, name=DEFAULT):
    """Build the esptool source archive in the pinned helper environment, then verify the installed set."""
    env = dict(os.environ, PIP_NO_INDEX="1", PIP_CONFIG_FILE=os.devnull, PIP_NO_CACHE_DIR="1",
               PIP_DISABLE_PIP_VERSION_CHECK="1", PYTHONHASHSEED="0", SOURCE_DATE_EPOCH="315532800")
    env.pop("PIP_FIND_LINKS", None)
    lock = runtime / "python-inputs.txt"
    lock.write_text("".join(path.read_text() for path in LOCKS[RELEASES[name].get("runtime", name)]))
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


def restore(cache, runtime, sdk_zip, constraints, tools, name=DEFAULT):
    require(sys.version_info[:2] == (3, 12) and platform.system() == "Linux" and platform.machine() == "x86_64",
            "use CPython 3.12 on Linux x86-64 to restore these archives")
    runtime.mkdir(parents=True)
    try:
        if name.startswith("esp-idf@"):
            _extract(cache, runtime, sdk_zip, constraints, tools, name)
        else:
            _zephyr(cache, runtime, sdk_zip, name)
        print(f"Offline runtime verified at {runtime}")
    except BaseException:
        # Installed Python entry points embed the final path. Clean up only the
        # directory we created so a retry never selects a half-restored runtime.
        shutil.rmtree(runtime)
        raise


def _extract(cache, runtime, sdk_zip, constraints, tools, name):
    sdk = runtime / sdk_zip.stem
    subprocess.run(["unzip", "-q", sdk_zip, "-d", runtime], check=True)
    revision = subprocess.check_output(["git", "-C", sdk, "rev-parse", "HEAD"], text=True).strip()
    require(revision == RELEASES[name]["commit"], f"unexpected ESP-IDF commit {revision}")
    (runtime / "tools").mkdir()
    shutil.copyfile(constraints, runtime / "tools" / constraints.name)
    for tool, entry in tools.items():
        dest = runtime / tool
        dest.mkdir()
        strip = [] if tool == "esp-rom-elfs" else ["--strip-components=1"]
        subprocess.run(["tar", "-xf", entry, *strip, "-C", dest], check=True)
    python_environment(cache, runtime, name)
    subprocess.run([runtime / "venv/bin/python", "-B", sdk / "tools/check_python_dependencies.py",
                    "-c", runtime / "tools" / constraints.name, "-r", sdk / "tools/requirements/requirements.core.txt"],
                   check=True)


def _zephyr(cache, runtime, repo, name):
    sdk = runtime / "zephyr"
    # A new repository gets only local Git objects and no remote configuration.
    env = dict(PATH=os.environ["PATH"], LC_ALL="C", GIT_ALLOW_PROTOCOL="file", GIT_NO_REPLACE_OBJECTS="1")
    subprocess.run(["git", "init", "-q", sdk], env=env, check=True)
    subprocess.run(["git", "-C", sdk, "fetch", "--no-tags", "--depth=1", repo.as_uri(), "refs/heads/xplat"],
                   env=env, check=True)
    commit = RELEASES[name]["commit"]
    subprocess.run(["git", "-C", sdk, "checkout", "-q", "--detach", commit], env=env, check=True)
    require(archive_digest(sdk, commit, env) == ZEPHYR_TREE, "Zephyr archive changed during restore")
    python_environment(cache, runtime, name)
    subprocess.run([runtime / "venv/bin/python", "-I", "-m", "pip", "install", "--dry-run", "--no-index",
                    "--no-deps", "--disable-pip-version-check", "-q", "-r", sdk / "scripts/requirements-base.txt"],
                   env=dict(env, PIP_CONFIG_FILE=os.devnull), check=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    for name in ("fetch", "restore"):
        command = commands.add_parser(name, help="download missing inputs" if name == "fetch" else "verify and extract")
        command.add_argument("--sdk", choices=sorted(RELEASES), default=DEFAULT, help=f"default: {DEFAULT}")
        command.add_argument("--cache", type=Path, required=True)
        if name == "restore":
            command.add_argument("--runtime", type=Path, required=True, help="new directory on this host")
    args = parser.parse_args()
    try:
        cache = args.cache.resolve()
        inputs = cache_inputs(cache, args.action == "fetch", args.sdk)
        if args.action == "restore":
            restore(cache, args.runtime.resolve(), *inputs, name=args.sdk)
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        parser.exit(1, f"native SDK bootstrap failed: {exc}\n")


if __name__ == "__main__":
    main()
