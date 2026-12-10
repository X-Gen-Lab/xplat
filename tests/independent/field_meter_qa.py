"""Black-box acceptance of an installed XPlat wheel on a separately packaged Linux target."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import venv
import zipfile

FIXTURE = Path(__file__).resolve().parent / "field_meter"


def require(condition, detail):
    if not condition:
        raise RuntimeError(detail)


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def document(path):
    return json.loads(path.read_bytes())


def command(arguments, directory, env, *, rejection=None):
    run = subprocess.run([str(arg) for arg in arguments], cwd=directory, env=env, text=True,
                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT, check=False)
    if rejection is None:
        require(run.returncode == 0, f"{arguments[0]} exited {run.returncode}\n{run.stdout}")
    else:
        require(run.returncode != 0 and all(term in run.stdout for term in rejection),
                f"expected refusal mentioning {rejection}, got {run.returncode}\n{run.stdout}")
    return run.stdout.strip()


def modify(path, change):
    data = document(path)
    change(data)
    path.write_text(json.dumps(data) + "\n")


def install(root, wheel, env):
    environment = root / "env"
    venv.EnvBuilder(with_pip=False).create(environment)
    python = environment / "bin/python"
    source = shutil.copytree(FIXTURE / "backend", root / "inspector-source")
    wheels = root / "wheels"
    wheels.mkdir()
    command([sys.executable, "-m", "pip", "wheel", "--no-deps", "--no-index",
             "--no-build-isolation", "--wheel-dir", wheels, source], root, env)
    plugins = list(wheels.glob("field_meter_inspector-*.whl"))
    require(len(plugins) == 1, "expected one independently built backend wheel")
    command([sys.executable, "-m", "pip", "--python", python, "install", "--no-deps",
             "--no-index", wheel.resolve(), plugins[0]], root, env)
    return environment / "bin/xplat"


def stage(directory, cli, env, expected):
    command([cli, "configure"], directory, env)
    command([cli, "test", "--locked"], directory, env)
    image = directory / "build/meter-lab/current"
    result = document(image / "test-result.json")
    require(result["level"] == "host" and result["exit_code"] == 0, "wrong execution evidence")
    tested_sha = sha(image / "app.elf")
    command([cli, "package", "--locked"], directory, env)
    elf = image / "app.elf"
    require(elf.read_bytes()[:4] == b"\x7fELF", "missing linked target ELF")
    require(command([elf], directory, env) == expected, "unexpected byte-counter measurement")
    require(document(image / "resources.json")["meter_elf_sha256"] == sha(elf),
            "external backend did not inspect the delivered ELF")
    with zipfile.ZipFile(image / "field-meter.zip") as archive:
        require(hashlib.sha256(archive.read("app.elf")).hexdigest() == tested_sha == sha(elf),
                "packaged ELF differs from tested ELF")
    ir = document(image / "build-ir.json")
    require(ir["build"]["backend"] == "meter-gnu" and ir["board"] == "meter-bench",
            "wrong target/backend selected")
    require(ir["initialization"] == ["lifetime", "shift"], "unexpected initialization order")
    require(ir["resource_assignments"]["gpio.PULSE_B"]["owner"] == "shift", "wrong pin owner")
    require({"project/board/rev-a.json", "project/board/counter-host.json", "project/target.json",
             "project/provider/provider.json", "project/provider/counter.c"} <= set(ir["inputs"]),
            "untracked external input")
    symbols = command(["nm", "--defined-only", elf], directory, env)
    for symbol in ["xp_device_lifetime", "xp_device_shift", "field_counter_measure"]:
        require(symbol in symbols.split(), f"missing linked symbol {symbol}")
    inventory = document(image / "manifest.json")["files"]
    require(all(sha(image / name) == value for name, value in inventory.items()),
            "image inventory disagrees with payload")
    return image


def refusal(directory, cli, env, relative, mutate, reason):
    path = directory / relative
    original = path.read_bytes()
    image = directory / "build/meter-lab/current/app.elf"
    prior = sha(image)
    try:
        modify(path, mutate)
        failure = command([cli, "configure"], directory, env, rejection=reason)
        require(sha(image) == prior, "rejected reconfiguration changed existing image")
        return failure.splitlines()[-1]
    finally:
        path.write_bytes(original)


def run(wheel, root):
    env = dict(os.environ, PYTHONNOUSERSITE="1", PIP_DISABLE_PIP_VERSION_CHECK="1")
    for key in ["PYTHONPATH", "XPLAT_ROOT"]:
        env.pop(key, None)
    cli = install(root, wheel, env)
    outcomes = {"wheel_sha256": sha(wheel), "verification": "host/T4", "physical_runs": 0}
    projects = [shutil.copytree(FIXTURE, root / dirname, ignore=shutil.ignore_patterns("backend"))
                for dirname in ["south", "north"]]
    images = [stage(project, cli, env, "meter first=15 second=55") for project in projects]
    files = ["app.elf", "build-ir.json", "platform.lock", "resources.json", "link.map", "manifest.json", "field-meter.zip"]
    for name in files:
        require(sha(images[0] / name) == sha(images[1] / name), f"relocation changed {name}")
    outcomes["relocated_identical"] = files
    outcomes["elf_sha256"] = sha(images[0] / "app.elf")
    project = projects[0]

    checks = {}
    checks["missing-capability"] = refusal(project, cli, env, "app/component.json",
            lambda doc: doc["requires"].update({"sensor.unavailable": 1}), ["sensor.unavailable"])
    checks["bad-scale"] = refusal(project, cli, env, "project.json",
            lambda doc: doc["hardware"]["devices"]["shift"]["params"].update(scale=33),
            ["shift", "scale", "33"])
    checks["pin-ownership"] = refusal(project, cli, env, "project.json",
            lambda doc: doc["hardware"].update(claims=[{"owner": "inspection", "resource": "gpio.PULSE_B"}]),
            ["gpio.PULSE_B", "inspection", "shift"])
    checks["init-cycle"] = refusal(project, cli, env, "project.json",
            lambda doc: doc["hardware"]["devices"]["lifetime"].update(after=["shift"]),
            ["cycle", "lifetime", "shift"])
    checks["missing-abi"] = refusal(project, cli, env, "provider/provider.json",
            lambda doc: doc.pop("device_bindings"), ["static binding ABI", "device.counter@1"])
    source = project / "provider/counter.c"
    original = source.read_bytes()
    try:
        source.write_bytes(original + b"\n/* Transducer revision B. */\n")
        diagnostic = command([cli, "build", "--locked"], project, env, rejection=["lock"])
        checks["stale-provider"] = diagnostic.splitlines()[-1]
        require(sha(images[0] / "app.elf") == outcomes["elf_sha256"], "failed lock changed prior ELF")
    finally:
        source.write_bytes(original)
    modify(project / "project.json", lambda doc: doc["hardware"]["devices"]["lifetime"]["params"].update(scale=7))
    updated = stage(project, cli, env, "meter first=35 second=55")
    require(sha(updated / "app.elf") != outcomes["elf_sha256"], "new configuration kept old ELF")
    outcomes["observed_stdout"] = ["meter first=15 second=55", "meter first=35 second=55"]
    outcomes["rejections"] = checks
    return outcomes


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wheel", required=True, type=Path)
    parser.add_argument("--out", type=Path, help="write the checks, diagnostics and image digest as JSON")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="field-meter-qa-") as root:
        result = run(args.wheel.resolve(), Path(root))
    text = json.dumps(result, indent=2, sort_keys=True) + "\n"
    if args.out:
        args.out.write_text(text)
    print(text, end="")


if __name__ == "__main__":
    main()
