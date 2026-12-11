"""An executor runs an already linked image and returns its observed test evidence."""
import json
from pathlib import Path
import shutil

from xplat_engine.common import file_hash

REPORT_METADATA = {"level", "passed", "executor", "model", "model_version", "runner", "scope", "version", "command"}


def model_program(env, *names):
    for name in names:
        selected = shutil.which(name, path=env["PATH"])
        if selected:
            return Path(selected).absolute()
    return None


def program_identity(env, *names):
    selected = model_program(env, *names)
    return {"command": selected.name, "sha256": file_hash(selected)} if selected else {"available": False}


def contains_observation(value):
    if isinstance(value, dict):
        return any(contains_observation(item) for item in value.values())
    if isinstance(value, list):
        return any(contains_observation(item) for item in value)
    if isinstance(value, str):
        return bool(value.strip())
    return value is not None


def validate_report(report, *, require_status=False):
    """Check a report; require explicit success for new executions."""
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
    metadata = REPORT_METADATA if require_status else {"level", "passed"}
    if not any(contains_observation(value) for key, value in report.items() if key not in metadata):
        raise ValueError("executor returned no test observation")
