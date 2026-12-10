"""Fingerprint the complete set of GNU compiler executables selected for a build."""
from pathlib import Path
import shutil
import subprocess

from .common import file_hash, require


def run_text(argv, env):
    return subprocess.check_output(argv, env=env, text=True).strip()


def object_symbols(nm, objects, cwd, env):
    """Read externally visible definitions and references, attributed to their input source."""
    if not objects:
        return
    listing = subprocess.check_output([nm, "-A", "-P", "-g", *objects], cwd=cwd, env=env, text=True)
    for line in listing.splitlines():
        filename, _, record = line.rpartition(": ")
        fields = record.split()
        require(filename in objects and len(fields) >= 2, f"unrecognized GNU nm record: {line}")
        symbol, kind = fields[:2]
        if kind in {"w", "v"}:
            continue  # Optional undefined references.
        yield objects[filename], symbol, "weak" if kind in {"W", "V"} else kind


def fingerprint(tools, env):
    compiler = tools["gcc"]
    result = {}
    for key, path in tools.items():
        result[key] = {"version": run_text([path, "--version"], env).splitlines()[0],
                       "sha256": file_hash(path)}
    for key in ("cc1", "as", "ld", "collect2"):
        name = run_text([compiler, "-print-prog-name=" + key], env)
        location = shutil.which(name, path=env["PATH"])
        require(location, f"missing compiler helper: {key} ({name})")
        result[key] = {"sha256": file_hash(Path(location))}
    return result
