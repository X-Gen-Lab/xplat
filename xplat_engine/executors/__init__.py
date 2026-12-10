"""An executor runs an already linked image and returns its observed test evidence."""


def validate_report(report):
    """A successful execution has a level and an observation. Failures cannot be published."""
    if not isinstance(report, dict) or report.get("level") not in ("host", "model", "physical"):
        raise ValueError("executor must return test evidence with an execution level")
    if "passed" in report and report["passed"] is not True:
        raise ValueError("executor reported an unsuccessful test")
    if "exit_code" in report and (type(report["exit_code"]) is not int or report["exit_code"] != 0):
        raise ValueError(f"executor reported an unsuccessful exit_code: {report['exit_code']!r}")
    if not report.keys() - {"level", "passed"}:
        raise ValueError("executor returned no test observation")
