"""Check workflow permissions and exercise its draft-file reconciliation without GitHub writes."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile

import yaml


def require(ok, message):
    if not ok:
        raise ValueError(message)


def examine(root):
    folder = root / ".github/workflows"
    files = {path.name: yaml.safe_load(path.read_text()) for path in folder.glob("*.yml")}
    staging = files.pop("stage-tagged-software.yml")
    for name, workflow in files.items():
        require(isinstance(workflow.get("permissions"), dict), f"{name} has implicit workflow permissions")
        for job in workflow["jobs"].values():
            permissions = job.get("permissions", workflow["permissions"])
            require(isinstance(permissions, dict) and set(permissions.values()) <= {"read", "none"},
                    f"{name} build or test job has write access")
            for step in [job, *job.get("steps", [])]:
                action = step.get("uses")
                if action and not action.startswith("./"):
                    require(re.search(r"@[a-f0-9]{40}$", action), f"{name} has an unpinned action: {action}")
    trigger = staging.get("on", staging.get(True))  # PyYAML accepts YAML 1.1 Boolean keys.
    require(set(trigger) == {"workflow_dispatch"}, "staging must be explicitly requested")
    require(set(staging["jobs"]) == {"verify", "stage"}, "unexpected staging jobs")
    verify, upload = staging["jobs"]["verify"], staging["jobs"]["stage"]
    require(verify["if"] == "github.ref == 'refs/heads/main'", "staging must start on main")
    permissions = verify.get("permissions", staging["permissions"])
    require(set(permissions.values()) == {"read"} and upload["needs"] == "verify", "verify must be read-only")
    require(upload["permissions"] == {"contents": "write", "actions": "read"}, "unexpected staging permissions")
    require(all("uses" not in step for step in upload["steps"]), "write job imports external job code")
    commands = "\n".join(step.get("run", "") for step in upload["steps"])
    require("checkout" not in commands and "tools/" not in commands and "gh release upload" in commands,
            "write job must only reconcile and upload previously verified bytes")
    program = re.search(r"<<'PY'\n(.*?)\nPY\n", commands, re.S)
    require(program is not None, "draft reconciliation program missing")
    print(f"{len(files)} build/test workflows read-only; manual draft staging separates verification from upload")
    return program[1]


def exercise(program):
    def digest(data):
        return hashlib.sha256(data).hexdigest()

    with tempfile.TemporaryDirectory() as scratch:
        work = Path(scratch)
        bundle = work / "assets"
        bundle.mkdir()
        data = b"identified candidate\n"
        checksums = (digest(data) + "  notes.txt\n").encode()
        (bundle / "notes.txt").write_bytes(data)
        (bundle / "SHA256SUMS").write_bytes(checksums)
        draft_file = work / "draft.json"
        draft = {"draft": True, "tag_name": "v0.4.0", "target_commitish": "1" * 40, "assets": []}

        def run(phase, expected):
            draft_file.write_text(json.dumps(draft))
            result = subprocess.run([sys.executable, "-", bundle, draft_file, phase, "v0.4.0", "1" * 40],
                                    input=program, capture_output=True, text=True)
            require((result.returncode == 0) == expected, f"{phase}: {result.stderr} {result.stdout}")
            return result.stdout.splitlines()

        require(run("stage", True) == ["SHA256SUMS", "notes.txt"], "missing files differ")
        run("final", False)
        draft["assets"] = [{"name": n, "digest": "sha256:" + digest(d)}
                           for n, d in (("notes.txt", data), ("SHA256SUMS", checksums))]
        require(run("final", True) == [], "complete draft should require no uploads")
        draft["assets"][0]["digest"] = "sha256:" + "0" * 64
        run("stage", False)
        draft.update(assets=[], target_commitish="2" * 40)
        run("stage", False)
        print("empty and complete draft, missing final asset, changed digest and changed commit checked offline")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[3])
    exercise(examine(parser.parse_args().root.resolve()))
