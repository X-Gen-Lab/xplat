#!/usr/bin/env python3
"""Run real cold, warm, changed and corrupted GNU builds through the public CLI."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time


ROOT = Path(__file__).resolve().parents[2]


def exercise(work):
    project = work / "project"
    shutil.copytree(ROOT / "examples/stm32", project)
    output = work / "output"
    cache = output / ".gnu-objects"
    current = output / "current"
    measurements = {}

    def run(command, *extra, rejected=None):
        result = subprocess.run([sys.executable, ROOT / "xplat.py", command, "--project", "project.json",
                                 "--out-dir", output, *extra], cwd=project, capture_output=True, text=True)
        if rejected is None and result.returncode or rejected and (not result.returncode or rejected not in result.stderr):
            raise ValueError(f"unexpected {command} status {result.returncode}: {result.stderr[-1100:]}")
        return result

    def trial(name, misses):
        start = time.perf_counter()
        run("build", "--locked")
        elapsed = time.perf_counter() - start
        stats = json.loads((cache / "last.json").read_bytes())
        compiled = [s for s, row in stats.items() if not row["hit"]]
        if not stats or compiled != (sorted(stats) if misses is None else misses):
            raise ValueError(f"unexpected misses during {name}: {compiled}")
        run("verify")
        digest = hashlib.sha256((current / "app.elf").read_bytes()).hexdigest()
        measurements[name] = {"seconds": round(elapsed, 3), "compiled": compiled, "hits": len(stats) - len(compiled),
                              "elf": digest, "generation": current.resolve().name}
        return stats

    run("configure")
    trial("cold", None)
    stats = trial("warm", [])
    source = "project/constructor.cpp"
    entry = cache / stats[source]["key"]
    entry.write_bytes(entry.read_bytes()[:-1])
    if "discarded" not in trial("corruption", [source])[source]:
        raise ValueError("corruption not detected")
    if len({row["generation"] for row in measurements.values()}) != 1:
        raise ValueError("warm or repaired image differs from cold build")
    entry.unlink()
    entry.symlink_to(project / "project.json")
    run("build", "--locked", rejected="must not be a symlink")
    entry.unlink()
    cpp = project / "constructor.cpp"
    original = cpp.read_text()
    cpp.write_text(original.replace("= 41", "= 43"))
    run("build", "--locked", rejected="lock input digest changed")
    run("configure")
    trial("one-unit", [source])
    if measurements["one-unit"]["elf"] == measurements["cold"]["elf"]:
        raise ValueError("changed unit missing from executable")
    cpp.write_text(original + "\nintentionally_failed_translation invalid;\n")
    run("configure")
    run("build", "--locked", rejected="intentionally_failed_translation")
    if current.resolve().name != measurements["one-unit"]["generation"]:
        raise ValueError("failed compilation replaced last good generation")
    cpp.write_text(original)
    run("configure")
    trial("restore", [source])
    if measurements["restore"]["generation"] != measurements["cold"]["generation"]:
        raise ValueError("recovered generation does not match original")
    return measurements


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", type=Path, required=True)
    options = parser.parse_args()
    with tempfile.TemporaryDirectory() as work:
        report = exercise(Path(work))
    options.report.write_text(json.dumps(report, indent=2) + "\n")
