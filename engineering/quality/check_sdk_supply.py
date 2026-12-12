#!/usr/bin/env python3
"""Compare one restored SDK with its offline archives, Python locks and official constraints."""
import argparse
from pathlib import Path
import runpy
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
if not __package__:
    sys.path[:0] = [str(ROOT), str(ROOT / "host/src")]

from engineering.quality.check_idf_sdk import clean_source
from engineering.release.release_matrix import digest, document, encoded, require
from xplat_engine.infrastructure.toolchain import build_env
from xplat_engine.model.native_sdk import RELEASES

CI = ROOT / "engineering/ci/ci"
DOCTOR = {"esp-idf@5.4.2": "esp32s3-idf", "esp-idf@5.5.6": "esp32c3-idf", "zephyr@4.2.0": "zephyr-native"}
WATCH = ("cryptography", "ecdsa", "urllib3")


def constraints(path, packages):
    """Check applicable bounds for these Linux CPython 3.12 input locks."""
    from packaging.requirements import Requirement
    from packaging.version import Version
    facts = {name: {"installed": packages.get(name), "constraints": []} for name in WATCH}
    if path is None:
        return facts
    for line in path.read_text().splitlines():
        if not line.startswith(WATCH):
            continue
        req = Requirement(line)
        if req.name not in facts or (req.marker and not req.marker.evaluate({"python_version": "3.12"})):
            continue
        fact = facts[req.name]
        require(fact["installed"] and Version(fact["installed"]) in req.specifier,
                f"{req.name}: installed version outside official SDK constraints")
        fact["constraints"].append(line)
        for clause in req.specifier:
            if clause.operator == "<=" and Version(clause.version) == Version(fact["installed"]):
                fact["at_official_ceiling"] = True
    for name, item in facts.items():
        require(item["constraints"] and item.get("at_official_ceiling"),
                f"{name}: official constraints allow a new review of supported upgrades")
    return facts


def registration(name, runtime, out):
    """Register and independently recompute all observed identities with an empty registry."""
    env = dict(build_env(), XPLAT_SDK_HOME=str(out / "registry"), PYTHONDONTWRITEBYTECODE="1",
               PIP_NO_INDEX="1", GIT_ALLOW_PROTOCOL="")
    for log, argv in (
        ("install.json", ["sdk", "install", name, "--from", runtime, "--in-place"]),
        ("inspect.json", ["sdk", "inspect", name]),
        ("list.json", ["sdk", "list"]),
        ("doctor.log", ["doctor", "--target", DOCTOR[name]]),
    ):
        with (out / log).open("wb") as stream:
            subprocess.run([sys.executable, "-I", ROOT / "xplat.py", *argv], env=env, cwd=out,
                           stdout=stream, check=True)
    register = document((out / "install.json").read_bytes())
    inspected = document((out / "inspect.json").read_bytes())
    listing = document((out / "list.json").read_bytes())
    require(inspected["sha256"] == register["sha256"] and
            [row["name"] for row in listing if row["installed"]] == [name], "registration identity mismatch")
    return inspected


def check_venv(bootstrap, name, cache, runtime, out):
    locks = bootstrap["LOCKS"][name]
    expected = b"".join(path.read_bytes() for path in locks)
    lock = runtime / "python-inputs.txt"
    require(lock.read_bytes() == expected, "runtime Python lock differs from reviewed inputs")
    (out / lock.name).write_bytes(expected)
    verifier = bootstrap["PYTHON_INPUTS"]
    env = dict(build_env(), PIP_NO_INDEX="1", GIT_ALLOW_PROTOCOL="")
    subprocess.run([runtime / "venv/bin/python", "-I", "-B", verifier, "--verify-installed", lock],
                   cwd=out, env=env, check=True)
    wheels = {file.name: digest(file) for file in sorted((runtime / "wheels").glob("*.whl"))}
    require(wheels == document((runtime / "wheel-sha256.json").read_bytes()), "restored wheel inventory changed")
    entries = runpy.run_path(str(verifier))["inputs"]
    inventory = []
    for scope, files in (("builder", [bootstrap["BUILDER"]]), ("runtime", locks)):
        for package, version, expected_sha, url in entries(files):
            filename = url.rsplit("/", 1)[1]
            require(digest(cache / filename) == expected_sha, f"changed source archive: {filename}")
            if scope == "runtime" and filename.endswith(".whl"):
                require(wheels.get(filename) == expected_sha, f"wheel differs from locked input: {filename}")
            inventory.append({"scope": scope, "distribution": package, "version": version,
                              "url": url, "sha256": expected_sha})
    require(len(wheels) == sum(item["scope"] == "runtime" for item in inventory), "incomplete built wheel set")
    return {"inputs": inventory, "wheels": wheels, "locks": {
        p.name: digest(p) for p in [bootstrap["BUILDER"], *locks]}}


def audit(src, name, cache, runtime, out):
    bootstrap = runpy.run_path(str(CI / "prepare-idf55.py"))
    _, constraint, tools = bootstrap["cache_inputs"](cache, False, name)
    inputs = check_venv(bootstrap, name, cache, runtime, out)
    record = registration(name, runtime, out)
    identity = record["identity"]
    release = RELEASES[name]
    require(identity["sdk"]["commit"] == release["commit"], "restored revision changed")
    require(identity["sdk_tools"].keys() == tools.keys(), "missing or additional native SDK tool installations")
    for tool, entry in identity["sdk_tools"].items():
        require(digest(tools[tool]) == entry["archive"]["sha256"], f"tool archive differs for {tool}")
    if constraint:
        (out / constraint.name).write_bytes(constraint.read_bytes())
    else:
        require(identity["git_archive_sha256"] == bootstrap["ZEPHYR_TREE"], "restored Zephyr archive differs")
    versions = {item["distribution"].lower(): item["version"] for item in identity["python_distributions"]}
    result = {"schema": 1, "commit": src.commit, "release": name, "identity_sha256": record["sha256"],
              "identity": identity, "python": inputs, "review": constraints(constraint, versions),
              "scope": "Controlled offline software qualification. Host dependencies only.",
              "organizational_risk_accepted": False,
              "constraint_source": ("https://dl.espressif.com/dl/esp-idf/" + constraint.name if constraint else None)}
    (out / "result.json").write_bytes(encoded(result))
    print(out / "result.json")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--revision", required=True)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--sdk", choices=sorted(DOCTOR), required=True)
    parser.add_argument("--cache", required=True, type=Path)
    parser.add_argument("--runtime", required=True, type=Path)
    args = parser.parse_args()
    out = args.out.resolve()
    audit(clean_source(args.revision, out), args.sdk, args.cache.resolve(), args.runtime.resolve(), out)


if __name__ == "__main__":
    main()
