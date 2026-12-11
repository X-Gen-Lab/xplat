"""An executor runs an already linked image and returns its observed test evidence."""
import json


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
    if "exit_code" not in report and not any(value not in (None, "", [], {}) for key, value in report.items()
                                            if key not in {"level", "passed"}):
        raise ValueError("executor returned no test observation")
    try:
        if json.loads(json.dumps(report, allow_nan=False, sort_keys=True)) != report:
            raise ValueError("non-JSON values in executor report")
    except (TypeError, ValueError, RecursionError) as error:
        raise ValueError("executor must return valid JSON evidence") from error
