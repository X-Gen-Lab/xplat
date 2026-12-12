#!/usr/bin/env python3
"""Validate the XPlat backlog and preview or explicitly synchronize GitHub issues."""
import argparse
import heapq
import json
from pathlib import Path
import re
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[2]
ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,47}")
REPO = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]*/[A-Za-z0-9][A-Za-z0-9_.-]*")
MARKER = re.compile(r"<!-- xplat:(issue|milestone):([A-Za-z0-9][A-Za-z0-9._-]{0,47}) -->")


def fail_unless(condition, message):
    if not condition:
        raise ValueError(message)


def unique_keys(pairs):
    obj = {}
    for key, value in pairs:
        fail_unless(key not in obj, f"duplicate JSON field: {key}")
        obj[key] = value
    return obj


def nonempty(value, field, *, line=False):
    fail_unless(isinstance(value, str) and value.strip() and value == value.strip()
                and "\x00" not in value, f"expected nonempty trimmed text: {field}")
    if line:
        fail_unless(len(value.splitlines()) == 1, f"expected a single line: {field}")
    fail_unless("<!-- xplat:" not in value, f"reserved identity marker in {field}")


def records(items, fields, kind):
    fail_unless(isinstance(items, list) and items, f"missing {kind} list")
    index = {}
    for item in items:
        fail_unless(isinstance(item, dict) and set(item) == set(fields.split()),
                    f"invalid {kind} fields; expected {fields}")
        key = item["id"]
        fail_unless(isinstance(key, str) and ID.fullmatch(key), f"invalid {kind} id: {key}")
        fail_unless(key not in index, f"duplicate {kind} id: {key}")
        nonempty(item["title"], f"{key}.title", line=True)
        fail_unless(len(item["title"]) <= 200, f"title too long: {key}")
        index[key] = item
    return index


def topological(tasks):
    children = {key: [] for key in tasks}
    pending = {}
    for key, task in tasks.items():
        parents = task["depends_on"]
        fail_unless(isinstance(parents, list) and all(isinstance(k, str) for k in parents),
                    f"invalid depends_on: {key}")
        fail_unless(len(set(parents)) == len(parents), f"duplicate dependency: {key}")
        for parent in parents:
            fail_unless(parent in tasks, f"unknown dependency: {key} -> {parent}")
            children[parent].append(key)
        pending[key] = len(parents)
    queue = [key for key in tasks if pending[key] == 0]
    heapq.heapify(queue)
    order = []
    while queue:
        key = heapq.heappop(queue)
        order.append(key)
        for child in children[key]:
            pending[child] -= 1
            if pending[child] == 0:
                heapq.heappush(queue, child)
    blocked = [key for key in tasks if pending[key] > 0]
    fail_unless(not blocked, f"dependency cycle blocks: {', '.join(blocked)}")
    return order


WORK_STATES = {"TODO", "DESIGN", "IMPLEMENTING", "TESTING", "REVIEW", "DONE", "BLOCKED"}
LEGACY_STATES = {"ready", "planned", "blocked", "in_progress", "done"}


def completed(task):
    return task["state"] in {"DONE", "done"}


def validate(data):
    fail_unless(isinstance(data, dict) and set(data) == {"milestones", "tasks"}, "invalid backlog fields")
    milestones = records(data["milestones"], "id title description", "milestone")
    tasks = records(data["tasks"], "id title milestone area depends_on acceptance evidence role state", "task")
    titles = [m["title"].casefold() for m in milestones.values()]
    fail_unless(len(set(titles)) == len(titles), "duplicate milestone title")
    task_titles = [t["title"].casefold() for t in tasks.values()]
    fail_unless(len(set(task_titles)) == len(task_titles), "duplicate plain issue title")
    for m in milestones.values():
        nonempty(m["description"], f"{m['id']}.description")
    for key, task in tasks.items():
        fail_unless(isinstance(task["milestone"], str) and task["milestone"] in milestones,
                    f"unknown milestone on {key}")
        for field in ("area", "role", "state"):
            nonempty(task[field], f"{key}.{field}", line=True)
        fail_unless(re.fullmatch(r"[a-z0-9][a-z0-9-]{0,40}", task["area"]), f"invalid area: {key}")
        states = WORK_STATES if task["milestone"] == "V04" else LEGACY_STATES | WORK_STATES
        fail_unless(task["state"] in states, f"unknown planning state: {key}")
        for field in ("acceptance", "evidence"):
            values = task[field]
            fail_unless(isinstance(values, list) and values, f"missing {key}.{field} list")
            for value in values:
                nonempty(value, f"{key}.{field}", line=True)
    return milestones, tasks, topological(tasks)


def marker(kind, key):
    return f"<!-- xplat:{kind}:{key} -->"


def issue_title(task):
    return f"[{task['id']}] {task['title']}"


def issue_body(task, refs):
    links = [f"{key} (#{refs[key]})" if key in refs else key for key in task["depends_on"]]
    return "\n".join([
        marker("issue", task["id"]), "",
        f"负责角色　{task['role']}", f"\n立项状态　{task['state']}",
        f"\n里程碑　{task['milestone']}", f"\n依赖任务　{'、'.join(links) if links else '无'}",
        "", "## 验收条件", "",
        *(f"- [ ] {item}" for item in task["acceptance"]),
        "", "## 验收证据", "",
        *(f"- {item}" for item in task["evidence"]),
    ])


def preview(milestones, tasks, order):
    sections = ["# 项目里程碑与 Issue 预览", "", "## 里程碑", ""]
    sections.extend(f"- {key} · {m['title']}。{m['description']}" for key, m in milestones.items())
    for key in order:
        task = tasks[key]
        sections.extend(["", f"## {issue_title(task)}", "", f"标签　area:{task['area']}",
                         "", issue_body(task, {})])
    return "\n".join(sections) + "\n"


class GitHub:
    def __init__(self, repo):
        self.path = f"repos/{repo}"

    def request(self, method, path, data=None):
        cmd = ["gh", "api", "--method", method, f"{self.path}/{path}"]
        if data is not None:
            cmd += ["--input", "-"]
        response = subprocess.run(cmd, input=json.dumps(data) if data is not None else None,
                                  text=True, capture_output=True)
        if response.returncode:
            raise RuntimeError(f"{method} {path} failed: {response.stderr.strip()}")
        return json.loads(response.stdout)

    def pages(self, path, query=""):
        records = []
        for page in range(1, sys.maxsize):
            batch = self.request("GET", f"{path}?{query}per_page=100&page={page}")
            fail_unless(isinstance(batch, list), f"unexpected page: {path}")
            records.extend(batch)
            if len(batch) < 100:
                break
        return records


def match_records(kind, desired, remote):
    """Match before writing; ambiguous identities require an operator decision."""
    matches = {}
    used = set()
    field = "body" if kind == "issue" else "description"
    for key, spec in desired.items():
        matched = []
        for item in remote:
            stable_ids = {m[1] for m in MARKER.findall(item.get(field) or "") if m[0] == kind}
            title = item["title"]
            title_match = title == spec["title"] or title.startswith(f"[{key}] ")
            if kind == "issue":
                stable_ids.update(label["name"][len("xplat-id:"):] for label in item.get("labels", [])
                                  if label["name"].startswith("xplat-id:"))
            if key in stable_ids or title_match:
                fail_unless(not (stable_ids - {key}), f"conflicting identity: {kind} #{item['number']}")
                matched.append(item)
        fail_unless(len(matched) <= 1, f"multiple remote matches: {kind} {key}")
        if matched:
            item = matched[0]
            fail_unless(item["number"] not in used, f"reused remote {kind} #{item['number']}")
            used.add(item["number"])
            matches[key] = item
    return matches


def ensure_label(api, labels, name):
    if name.casefold() not in labels:
        api.request("POST", "labels", {"name": name, "color": "356892"})
        labels.add(name.casefold())


def synchronize(api, milestones, tasks, order, emit=print):
    remote_milestones = api.pages("milestones", "state=all&")
    remote_issues = [issue for issue in api.pages("issues", "state=all&") if "pull_request" not in issue]
    labels = {entry["name"].casefold() for entry in api.pages("labels")}
    m_map = match_records("milestone", milestones, remote_milestones)
    i_map = match_records("issue", tasks, remote_issues)
    for key, m in milestones.items():
        if key not in m_map:
            m_map[key] = api.request("POST", "milestones", {
                "title": m["title"], "description": marker("milestone", key) + "\n\n" + m["description"]})
        emit(f"{key} -> milestone #{m_map[key]['number']}")
    refs = {}
    for key in order:
        task = tasks[key]
        area = "area:" + task["area"]
        ensure_label(api, labels, area)
        milestone = m_map[task["milestone"]]["number"]
        item = i_map.get(key)
        if item is None:
            item = api.request("POST", "issues", {
                "title": issue_title(task), "body": issue_body(task, refs),
                "labels": [area], "milestone": milestone})
        else:
            issue_path = f"issues/{item['number']}"
            desired = [area]
            if marker("issue", key) not in (item.get("body") or ""):
                # Give adopted text-only issues a durable identity without editing their body.
                identity = f"xplat-id:{key}"
                ensure_label(api, labels, identity)
                desired.append(identity)
            existing = {entry["name"].casefold() for entry in item["labels"]}
            missing = [name for name in desired if name.casefold() not in existing]
            if missing:
                api.request("POST", issue_path + "/labels", {"labels": missing})
            current = item.get("milestone")
            if current is None:
                api.request("PATCH", issue_path, {"milestone": milestone})
            elif current["number"] != milestone:
                emit(f"{key} keeps existing milestone #{current['number']} (plan #{milestone})")
        refs[key] = item["number"]
        emit(f"{key} -> issue #{item['number']}")
    return refs


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--backlog", type=Path, default=ROOT / "engineering/governance/backlog.json")
    parser.add_argument("--preview-file", type=Path, help="write Markdown preview to this file")
    parser.add_argument("--apply", action="store_true", help="synchronize with GitHub")
    parser.add_argument("--repo", help="explicit owner/repo for --apply")
    args = parser.parse_args()
    if args.apply and not (args.repo and REPO.fullmatch(args.repo)):
        parser.error("--apply requires --repo owner/repo")
    try:
        data = json.loads(args.backlog.read_text(encoding="utf-8"), object_pairs_hook=unique_keys)
        plan = validate(data)
        if args.preview_file:
            args.preview_file.write_text(preview(*plan), encoding="utf-8")
        if args.apply:
            synchronize(GitHub(args.repo), *plan)
        elif not args.preview_file:
            sys.stdout.write(preview(*plan))
    except (ValueError, OSError, RuntimeError) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
