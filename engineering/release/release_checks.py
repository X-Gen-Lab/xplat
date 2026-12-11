#!/usr/bin/env python3
"""Select the latest complete main push checks for one exact software release commit."""
import argparse
import json
import re
import subprocess
import sys


REQUIRED_JOBS = {
    "ci.yml": {"Host contracts and product package"},
    "docs.yml": {"Build searchable docs and check links"},
    "upstream-components.yml": {"upstream"},
    "reproducibility.yml": {
        "first / native / replay (esp-idf, esp32s3, esp32s3-idf)",
        "first / native / replay (zephyr, zephyr, zephyr-native)",
        "second / native / replay (esp-idf, esp32s3, esp32s3-idf)",
        "second / native / replay (zephyr, zephyr, zephyr-native)",
        "first / rebuild",
        "second / rebuild",
        "Compare independent firmware locks and bytes",
    },
}


def latest(workflow, repository, revision, response):
    runs = response["workflow_runs"]
    if not runs or len(runs) != response["total_count"]:
        raise ValueError(f"{workflow}: required check missing or run history incomplete")
    for run in runs:
        if (run["repository"]["full_name"] != repository or run["head_repository"]["full_name"] != repository
                or run["path"] != ".github/workflows/" + workflow or run["head_sha"] != revision
                or run["head_branch"] != "main" or run["event"] != "push"):
            raise ValueError(f"{workflow}: unexpected workflow identity or source commit")
    run = max(runs, key=lambda r: (r["run_number"], r["run_attempt"]))
    if run["status"] != "completed" or run["conclusion"] != "success":
        raise ValueError(f"{workflow}: latest run {run['id']} attempt {run['run_attempt']} "
                         f"is {run['status']}/{run['conclusion']}")
    return run["id"]


def require_job_results(workflow, revision, run_id, response):
    jobs = response["jobs"]
    by_name = {job["name"]: job for job in jobs}
    if len(jobs) != response["total_count"] or len(jobs) != len(by_name):
        raise ValueError(f"{workflow}: incomplete or duplicate job results")
    for name in sorted(REQUIRED_JOBS[workflow]):
        job = by_name.get(name)
        if job is None:
            raise ValueError(f"{workflow}: required job missing: {name}")
        if (job["run_id"] != run_id or job["head_sha"] != revision
                or job["status"] != "completed" or job["conclusion"] != "success"):
            raise ValueError(f"{workflow}: required job did not succeed for run {run_id} at {revision}: {name}")


def required_checks(repository, revision):
    if not re.fullmatch(r"[a-f0-9]{40}", revision) or not re.fullmatch(r"[\w.-]+/[\w.-]+", repository):
        raise ValueError("invalid repository or revision")
    ids = {}
    for workflow in REQUIRED_JOBS:
        result = subprocess.check_output(["gh", "api", "-X", "GET",
            f"repos/{repository}/actions/workflows/{workflow}/runs", "-f", "branch=main", "-f", "event=push",
            "-f", "head_sha=" + revision, "-F", "per_page=100"], text=True)
        run_id = latest(workflow, repository, revision, json.loads(result))
        result = subprocess.check_output(["gh", "api", "-X", "GET", f"repos/{repository}/actions/runs/{run_id}/jobs",
                                          "-f", "filter=latest", "-F", "per_page=100"], text=True)
        require_job_results(workflow, revision, run_id, json.loads(result))
        ids[workflow] = run_id
        print(f"{workflow}: https://github.com/{repository}/actions/runs/{run_id}", file=sys.stderr)
    return ids


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repository", required=True)
    parser.add_argument("--revision", required=True)
    args = parser.parse_args()
    try:
        print(required_checks(args.repository, args.revision)["reproducibility.yml"])
    except (KeyError, OSError, ValueError, subprocess.SubprocessError) as error:
        sys.exit(f"Release checks rejected: {error}")
