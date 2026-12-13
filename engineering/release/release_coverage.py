#!/usr/bin/env python3
"""Measure candidate release coverage for each portable C and Host Engine core file."""
import argparse
import gzip
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
MIN_PERCENT = 90
PYTHON_MODULES = tuple("host/src/xplat_engine/" + name + ".py" for name in (
    "catalog/hardware", "catalog/modules", "catalog/pinmux", "model/device_binding", "model/hardware", "model/modules",
    "resolver/__init__", "resolver/capabilities", "resolver/device_binding", "resolver/devices",
    "resolver/resource_claims"))
PYTHON_TESTS = ("tests/host/test_composition.py", "tests/host/test_engine_ir.py",
                "tests/device/test_mcu_resources.py", "tests/host/test_provider_sdk_modules.py",
                "tests/device/test_hardware_composition.py", "tests/qualification/test_v03_coverage_cases.py",
                "tests/device/test_sdk_extensions.py", "tests/device/test_matrix.py", "tests/device/test_idf_console.py",
                "tests/device/test_esp_onboard.py", "tests/device/test_esp_services.py")
C_SOURCES = ("platform/components/adapters/link-v1/src/xplat_link.c", "platform/components/link.session/src/session.c",
             "platform/components/adapters/link-v1/src/link_packet.c", "platform/components/link.session/src/link_work.c", "platform/components/stream-transfer/src/xp_transfer.c")
C_CONTRACTS = {
    "platform/components/stream-transfer/tests/test_transfer.c": ("xp_transfer",),
    "platform/components/adapters/link-v1/tests/link_contracts.c": ("xplat_link",),
    "platform/components/link.session/tests/test_session.c": ("session", "link_packet", "xplat_link"),
    "platform/components/link.session/tests/test_link_work.c": ("link_work", "session", "link_packet", "xplat_link"),
    "platform/components/adapters/link-v1/tests/test_packet_api.c": ("link_packet", "xplat_link"),
    "tests/coverage/test_refusal_paths.c": ("session", "link_packet", "xplat_link"),
}
INCLUDES = ("platform/components/adapters/link-v1/include", "platform/components/foundation.crc16/include",
            "platform/components/link.session/include", "platform/contracts/core", "platform/contracts/time", "platform/contracts/io",
            "platform/contracts/device", "platform/contracts/execution", "platform/components/stream-transfer/include")
REPORT_FORMAT = "xplat-core-coverage-v1"


def measured(source, metric, covered, total, missing):
    if total <= 0 or not 0 <= covered <= total or len(missing) != total - covered:
        raise ValueError(f"{source}: incomplete {metric} coverage counters")
    return {
        "source": source, "sha256": hashlib.sha256((ROOT / source).read_bytes()).hexdigest(),
        "metric": metric, "covered": covered, "total": total,
        "percent": round(covered * 100 / total, 2), "passed": covered * 100 >= MIN_PERCENT * total,
        "missing": missing,
    }


def run(args, cwd, env=None):
    subprocess.run(args, check=True, cwd=cwd, env=env, stdout=sys.stderr)


def python_coverage(work):
    try:
        import coverage
    except ImportError as error:
        raise ValueError("install coverage.py for this Python interpreter (Debian: python3-coverage)") from error
    # A new data file and explicit settings prevent a previous measurement or a
    # contributor's personal .coveragerc from altering the release threshold.
    rc = work / "coveragerc"
    rc.write_text("[run]\nbranch = True\ninclude =\n" +
                  "".join(f"    {name}\n" for name in PYTHON_MODULES), encoding="utf-8")
    env = dict(os.environ, COVERAGE_FILE=str(work / "python.coverage"), COVERAGE_RCFILE=str(rc))
    for source in PYTHON_TESTS:
        if not (ROOT / source).is_file():
            raise ValueError(f"missing Python contract suite: {source}")
        run([sys.executable, "-m", "coverage", "run", "--append", "-m", "unittest", "discover",
             "-s", "tests", "-p", Path(source).name], ROOT, env)
    data = work / "python.json"
    run([sys.executable, "-m", "coverage", "json", "-o", data], ROOT, env)
    files = json.loads(data.read_text())["files"]
    rows = []
    for source in PYTHON_MODULES:
        if source not in files:
            raise ValueError(f"{source}: no instrumented branch data")
        item = files[source]
        rows.append(measured(source, "branches", item["summary"]["covered_branches"],
                             item["summary"]["num_branches"], item["missing_branches"]))
    return rows, coverage.__version__


def executable(name):
    found = shutil.which(name)
    if not found:
        raise ValueError(f"missing coverage tool: {name}")
    return found


def c_coverage(work):
    gcc, gcov = executable("gcc"), executable("gcov")
    flags = ["-std=c99", "-O0", "--coverage", "-fprofile-abs-path", "-Wall", "-Wextra", "-Werror"]
    includes = ["-I" + str(ROOT / name) for name in INCLUDES]
    objects = {}
    for source in C_SOURCES:
        obj = work / (Path(source).stem + ".o")
        run([gcc, *flags, *includes, "-c", ROOT / source, "-o", obj], work)
        objects[obj.stem] = obj
    for test, units in C_CONTRACTS.items():
        program = work / Path(test).stem
        run([gcc, "-std=c99", "-O0", "--coverage", *includes, ROOT / test,
             *(objects[unit] for unit in units), "-o", program], work)
        run([program], work)
    rows = []
    for source in C_SOURCES:
        obj = objects[Path(source).stem]
        folder = work / ("gcov-" + obj.stem)
        folder.mkdir()
        run([gcov, "--json-format", "-o", obj, ROOT / source], folder)
        reports = list(folder.glob("*.gcov.json.gz"))
        if len(reports) != 1:
            raise ValueError(f"{source}: expected one gcov JSON report")
        with gzip.open(reports[0], "rt", encoding="utf-8") as stream:
            report = json.load(stream)
        files = [f for f in report["files"] if Path(f["file"]).resolve() == ROOT / source]
        if len(files) != 1:
            raise ValueError(f"{source}: missing or ambiguous gcov file")
        executable_lines = {line["line_number"] for line in files[0]["lines"]}
        covered_lines = {line["line_number"] for line in files[0]["lines"] if line["count"] > 0}
        rows.append(measured(source, "lines", len(covered_lines), len(executable_lines),
                             sorted(executable_lines - covered_lines)))
    return rows, {
        "gcc": subprocess.check_output([gcc, "-dumpfullversion"], text=True).strip(),
        "gcov": subprocess.check_output([gcov, "--version"], text=True).splitlines()[0],
    }


def emit(report, output):
    data = json.dumps(report, indent=2, ensure_ascii=False) + "\n"
    if output is None:
        sys.stdout.write(data)
        return
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", dir=output.parent, delete=False, encoding="utf-8") as tmp:
        path = Path(tmp.name)
        try:
            tmp.write(data)
            tmp.close()
            path.replace(output)
        finally:
            path.unlink(missing_ok=True)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, help="write the JSON report to this path")
    args = parser.parse_args(argv)
    try:
        with tempfile.TemporaryDirectory(prefix="xplat-coverage-") as tmp:
            python_rows, coverage_version = python_coverage(Path(tmp))
            c_rows, c_tools = c_coverage(Path(tmp))
        rows = python_rows + c_rows
        report = {
            "format": REPORT_FORMAT, "level": "host", "minimum_per_file": MIN_PERCENT,
            "tools": {"python": sys.version.split()[0], "coverage.py": coverage_version, **c_tools},
            "suites": [*PYTHON_TESTS, *C_CONTRACTS],
            "files": rows, "passed": all(row["passed"] for row in rows),
        }
        emit(report, args.output)
        for row in rows:
            print(f"{row['source']} {row['metric']}: {row['covered']}/{row['total']} ({row['percent']}%)",
                  file=sys.stderr)
        return 0 if report["passed"] else 1
    except (KeyError, OSError, TypeError, ValueError, subprocess.SubprocessError) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        try:
            emit({"format": REPORT_FORMAT, "level": "host", "passed": False, "error": str(error)}, args.output)
        except OSError as output_error:
            print(f"could not write the coverage report: {output_error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
