"""Test a real SDK main that reports success before aborting, then repair it."""
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[3]


def exercise(home):
    project = home / "project"
    shutil.copytree(ROOT / "examples/native/esp-runtime", project)
    main = project / "app/runtime.c"
    original = main.read_bytes()
    args = ["--project", "project.json", "--out-dir", home / "out"]

    def invoke(*verb, error=None):
        run = subprocess.run([sys.executable, ROOT / "xplat.py", *verb, *args], cwd=project,
                             capture_output=True, text=True, timeout=900)
        if (run.returncode != int(bool(error)) or (error and error not in run.stderr)):
            raise RuntimeError(f"unexpected result for {verb}: {run.returncode}\n{run.stderr[-2600:]}")
        print(*verb, run.returncode, error or "ok", flush=True)

    main.write_text('#include <stdio.h>\n#include <stdlib.h>\n'
                    'void app_main(void) { puts("XPLAT PASS fixture"); fflush(stdout); abort(); }\n')
    invoke("configure")
    invoke("test", "--locked", error="application fault or restart")
    invoke("verify", "--require-test", error="missing or invalid image manifest")
    invoke("package", "--locked", error="no successful current test")
    main.write_bytes(original)
    invoke("configure")
    invoke("test", "--locked")
    invoke("verify", "--require-test")
    invoke("package", "--locked")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="xplat-idf-outcome-") as scratch:
        exercise(Path(scratch))
