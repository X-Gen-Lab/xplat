"""An executor runs an already linked image and returns its observed test evidence."""
from contextlib import contextmanager, suppress
import json
import os
from pathlib import Path
import select
import shutil
import signal
import subprocess

from xplat_engine.common import file_hash

REPORT_METADATA = {"level", "passed", "executor", "model", "model_version", "runner", "scope", "version", "command"}
IDENTITY_FIELDS = {"target", "board", "revision", "profile", "image"}
OBSERVATION_METADATA = REPORT_METADATA | IDENTITY_FIELDS | {
    "exit_code", "sha256", "cpu", "id", "case", "kind", "type", "sample_count",
}


def model_program(env, *names):
    for name in names:
        selected = shutil.which(name, path=env["PATH"])
        if selected:
            return Path(selected).absolute()
    return None


def program_identity(env, *names):
    selected = model_program(env, *names)
    return {"command": selected.name, "sha256": file_hash(selected)} if selected else {"available": False}


@contextmanager
def test_process(command, **options):
    """Clean up the launched process group when a host test fails or is interrupted."""
    with subprocess.Popen(command, start_new_session=True, **options) as child:
        try:
            yield child
        except BaseException:
            with suppress(ProcessLookupError):
                os.killpg(child.pid, signal.SIGKILL)
            raise


def wait_for_exit(child, timeout=5, *, observe_eof=False):
    if observe_eof:
        if not select.select([child.stdout], [], [], timeout)[0]:
            raise subprocess.TimeoutExpired(child.args, timeout)
        if os.read(child.stdout.fileno(), 1):
            raise ValueError("unexpected trailing application output")
    status = child.wait(timeout=timeout)
    if status:
        raise subprocess.CalledProcessError(status, child.args)
    return status


def contains_observation(value, metadata=frozenset()):
    if isinstance(value, dict):
        return any(contains_observation(item, metadata) for key, item in value.items()
                   if key not in metadata and not (metadata is OBSERVATION_METADATA and key.endswith("_sha256")))
    if isinstance(value, list):
        return any(contains_observation(item, metadata) for item in value)
    if isinstance(value, str):
        return bool(value.strip())
    return value is not None


def validate_report(report, *, require_status=False, plan=None, historical=False):
    """Check an execution report against its plan, or an archived report in its original format."""
    if not isinstance(report, dict) or report.get("level") not in ("host", "model", "physical"):
        raise ValueError("executor must return test evidence with an execution level")
    if "passed" in report and report["passed"] is not True:
        raise ValueError("executor reported an unsuccessful test")
    if "exit_code" in report and (type(report["exit_code"]) is not int or report["exit_code"] != 0):
        raise ValueError(f"executor reported an unsuccessful exit_code: {report['exit_code']!r}")
    if require_status and not report.keys() & {"passed", "exit_code"}:
        raise ValueError("executor must report passed=true or exit_code=0")
    try:
        if json.loads(json.dumps(report, allow_nan=False, sort_keys=True)) != report:
            raise ValueError("non-JSON values in executor report")
    except (TypeError, ValueError, RecursionError) as error:
        raise ValueError("executor must return valid JSON evidence") from error

    stream_capture = False
    if plan is not None:
        test = plan["test"]
        expected_level = test.get("fixture", {}).get("scope")
        executor = test["executor"].replace("-", "_")
        if expected_level is None:
            expected_level = {"host": "host", "link_posix": "host",
                              "stream_vectors": "host", "zephyr_native": "model"}.get(executor)
        if expected_level is not None and report["level"] != expected_level:
            raise ValueError(f"executor reported {report['level']} evidence for a {expected_level} test")
        if executor == "stream_vectors":
            captures = report.get("captures")
            if (report.get("runner") != test.get("runner") or
                    not isinstance(captures, list) or not captures or not all(isinstance(sample, str) for sample in captures)):
                raise ValueError("executor must report captured windows from the selected stream runner")
            stream_capture = True  # A window can legitimately capture zero octets.
        for field in IDENTITY_FIELDS & report.keys():
            if report[field] != plan.get(field):
                raise ValueError(f"executor reported a different {field} than the frozen test plan")
        vectors = test.get("files", {}).get("vectors")
        if vectors:
            for field in ("vector_sha256", "vectors_sha256"):
                if field in report and report[field] != plan["inputs"][vectors]:
                    raise ValueError("executor observed a different vector input than the frozen test plan")
    if historical or not require_status:
        metadata = REPORT_METADATA if require_status else {"level", "passed"}
        observed = any(contains_observation(value) for key, value in report.items() if key not in metadata)
    else:
        process_exit = (report["level"] == "host" and "exit_code" in report and
                        report.get("observed") == {"kind": "process-exit"})
        observed = process_exit or stream_capture or contains_observation(report, OBSERVATION_METADATA)
    if not observed:
        raise ValueError("executor returned no test observation")
