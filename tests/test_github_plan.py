import copy
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from engineering.governance.github_plan import GitHub, ROOT, preview, synchronize, validate


def sample():
    tasks = [{"id": key, "title": "Work " + key, "milestone": "G0", "area": "platform",
              "depends_on": dependencies, "acceptance": ["Run test"], "evidence": ["Save report"],
              "role": "QA", "state": "ready"} for key, dependencies in [("XP-2", ["XP-1"]), ("XP-1", [])]]
    return {"milestones": [{"id": "G0", "title": "Initial", "description": "Initial integration."}],
            "tasks": tasks}


class LocalGitHub:
    def __init__(self):
        self.milestones = [{"title": "Initial", "description": "Human note", "number": 5, "state": "closed"}]
        self.issues = []
        self.labels = []
        self.writes = []

    def pages(self, name, query=""):
        if name != "labels":
            assert query == "state=all&"
        return copy.deepcopy(getattr(self, name))

    def request(self, method, path, data):
        self.writes.append((method, path, copy.deepcopy(data)))
        if path == "labels":
            self.labels.append(data)
            return data
        if path == "milestones":
            item = {**data, "number": len(self.milestones) + 1}
            self.milestones.append(item)
            return item
        if path == "issues":
            item = {**data, "number": len(self.issues) + 20, "state": "open",
                    "milestone": {"number": data["milestone"]}, "labels": [{"name": l} for l in data["labels"]]}
            self.issues.append(item)
            return item
        item = next(i for i in self.issues if i["number"] == int(path.split("/")[1]))
        if method == "PATCH":
            assert set(data) == {"milestone"}
            item["milestone"] = {"number": data["milestone"]}
        else:
            assert path.endswith("/labels")
            item["labels"].extend({"name": l} for l in data["labels"])
        return item


class GithubPlanTests(unittest.TestCase):
    def test_offline_and_explicit_write_target(self):
        with tempfile.TemporaryDirectory() as temp:
            output = Path(temp) / "preview.md"
            script = ROOT / "engineering/governance/github_plan.py"
            result = subprocess.run([sys.executable, script, "--preview-file", output],
                                    env={"PATH": ""}, capture_output=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            text = output.read_text()
            source = json.loads((ROOT / "engineering/governance/backlog.json").read_text())
            for task in source["tasks"]:
                self.assertIn(f"<!-- xplat:issue:{task['id']} -->", text)
            result = subprocess.run([sys.executable, script, "--apply"],
                                    env={"PATH": ""}, capture_output=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(b"--repo owner/repo", result.stderr)

    def test_validation_and_topological_order(self):
        data = sample()
        self.assertEqual(validate(data)[2], ["XP-1", "XP-2"])
        self.assertIn("Save report", preview(*validate(data)))
        for field, value, error in [("depends_on", ["XP-2"], "cycle"), ("depends_on", ["BAD"], "unknown dependency"),
                                    ("milestone", "BAD", "unknown milestone"), ("state", "closed", "planning state"),
                                    ("evidence", [], "missing"), ("acceptance", [""], "nonempty")]:
            with self.subTest(field=field, value=value):
                changed = copy.deepcopy(data)
                changed["tasks"][0][field] = value
                with self.assertRaisesRegex(ValueError, error):
                    validate(changed)

    def test_synced_twice_and_dependency_issue_links(self):
        api = LocalGitHub()
        api.milestones.clear()
        plan = validate(sample())
        refs = synchronize(api, *plan, emit=lambda _: None)
        child = next(i for i in api.issues if i["number"] == refs["XP-2"])
        self.assertIn(f"XP-1 (#{refs['XP-1']})", child["body"])
        api.issues[0]["title"] = "Manually retitled"
        api.issues[0]["state"] = "closed"
        api.milestones[0]["title"] = "Manually retitled milestone"
        api.writes.clear()
        self.assertEqual(synchronize(api, *plan, emit=lambda _: None), refs)
        self.assertFalse(api.writes)
        self.assertEqual(api.issues[0]["state"], "closed")

    def test_adopt_and_preserve_human_metadata_ignore_pr(self):
        api = LocalGitHub()
        original = {"number": 3, "title": "Work XP-1", "body": "Human note", "state": "closed",
                    "labels": [{"name": "human"}], "milestone": {"number": 18}}
        api.issues = [original, {**original, "number": 4, "pull_request": {}}]
        plan = validate(sample())
        refs = synchronize(api, *plan, emit=lambda _: None)
        self.assertEqual(refs["XP-1"], 3)
        self.assertEqual(original["body"], "Human note")
        self.assertEqual(original["milestone"]["number"], 18)
        self.assertEqual(original["state"], "closed")
        self.assertIn({"name": "human"}, original["labels"])
        self.assertIn({"name": "xplat-id:XP-1"}, original["labels"])
        self.assertEqual(api.milestones[0]["description"], "Human note")
        original["title"] = "Human updated title"
        api.writes.clear()
        self.assertEqual(synchronize(api, *plan, emit=lambda _: None), refs)
        self.assertFalse(api.writes)

    def test_ambiguous_match_blocks_before_writes(self):
        api = LocalGitHub()
        api.issues = [{"number": n, "title": "Work XP-1", "body": "", "labels": []} for n in [1, 2]]
        with self.assertRaisesRegex(ValueError, "multiple remote matches"):
            synchronize(api, *validate(sample()), emit=lambda _: None)
        self.assertFalse(api.writes)

    def test_all_pages_fetched(self):
        api = GitHub("owner/repo")
        with patch.object(api, "request", side_effect=[list(range(100)), [100]]) as request:
            self.assertEqual(api.pages("issues", "state=all&"), list(range(101)))
            self.assertEqual(request.call_args.args, ("GET", "issues?state=all&per_page=100&page=2"))


if __name__ == "__main__":
    unittest.main()
