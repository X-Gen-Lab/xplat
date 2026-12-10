"""Fingerprint the complete set of GNU compiler executables selected for a build."""
from pathlib import Path
import shutil
import subprocess

from .common import file_hash, require


def run_text(argv, env):
    return subprocess.check_output(argv, env=env, text=True).strip()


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
