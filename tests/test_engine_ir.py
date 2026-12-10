"""A project-defined target joins static composition through public manifests."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from tools.composition import resolve

ROOT = Path(__file__).resolve().parents[1]


def write(path, content):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(content) if not isinstance(content, str) else content)


class EngineIRTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.sdk = self.root / "sdk"
        self.product = self.root / "external project"
        self.path = self.product / "project.json"
        self.module = dict(schema=2, kind="component", id="recorder", version="1.0.0",
                           sources=["reading.c"], headers=["include/weather/status.h"],
                           include_dirs=["include"], abi={"address_spaces": ["data"]},
                           dependencies=[], requires={}, provides={}, uses=[])
        self.target = dict(schema=1, kind="target", id="ambient-lab", board="sensor-v2", revision="r2",
                           domain="posix", image="app", backend="gnu", config={}, test={"executor":"host"},
                           abi={"c_byte_bits": 8, "address_spaces": ["data", "code"]})
        self.project = dict(schema=2, name="acquisition", target="ambient-lab", profile="host",
                            application="recorder", manifests=["recorder/component.json"], providers={},
                            target_manifests=["boards/lab.json"])
        write(self.path, self.project)
        write(self.product / "boards/lab.json", self.target)
        write(self.product / "recorder/component.json", self.module)
        write(self.product / "recorder/reading.c",
              '#include "weather/status.h"\nint main(void) { return TEMP_OK != 1; }\n')
        write(self.product / "recorder/include/weather/status.h", "#define TEMP_OK 1\n")
        write(self.sdk / "profiles/host.json", {"schema": 1, "id":"host", "allows":[]})

    def test_external_target_and_namespaced_headers_reach_the_ir(self):
        plan, paths = resolve(self.path, self.sdk)
        self.assertEqual(plan["format"], "xplat-build-ir-v1")
        self.assertEqual(plan["target"], "ambient-lab")
        self.assertEqual(plan["build"]["backend"], "gnu")
        self.assertEqual((plan["board"], plan["domain"], plan["image"]), ("sensor-v2", "posix", "app"))
        self.assertEqual(plan["include_dirs"], ["project/recorder/include"])
        self.assertEqual(plan["module_graph"], {"recorder": []})
        self.assertEqual(set(paths), set(plan["inputs"]))
        self.assertIn("project/boards/lab.json", plan["inputs"])
        self.assertNotIn(str(self.root), json.dumps(plan))
        cli = subprocess.run([sys.executable, ROOT / "xplat.py", "resolve", "--project", self.path],
                             text=True, capture_output=True)
        self.assertEqual(cli.returncode, 0, cli.stderr)
        self.assertEqual(json.loads(cli.stdout)["target"], "ambient-lab")

    def test_abi_mismatch_rejected_before_compilation(self):
        self.module["abi"] = {"address_spaces":["xdata"]}
        write(self.product / "recorder/component.json", self.module)
        with self.assertRaisesRegex(ValueError, "recorder.*address_spaces.*xdata"):
            resolve(self.path, self.sdk)

    def test_duplicate_target_rejected_and_unselected_target_source_not_locked(self):
        write(self.sdk / "hardware/targets/ambient-lab.json", self.target)
        with self.assertRaisesRegex(ValueError, "duplicate.*ambient-lab"):
            resolve(self.path, self.sdk)

    def test_namespace_exports_allow_distinct_status_headers_and_reject_alias(self):
        other = dict(self.module, id="bus", sources=[], headers=["pub/bus/status.h"], include_dirs=["pub"])
        write(self.product / "bus/component.json", other)
        write(self.product / "bus/pub/bus/status.h", "#define BUS_OK 0\n")
        self.module["dependencies"]=["bus"]
        write(self.product / "recorder/component.json", self.module)
        self.project["manifests"].append("bus/component.json")
        write(self.path, self.project)
        plan, _ = resolve(self.path, self.sdk)
        self.assertEqual(set(plan["include_dirs"]), {"project/bus/pub", "project/recorder/include"})
        other["headers"]=["pub/weather/status.h"]
        write(self.product / "bus/component.json", other)
        write(self.product / "bus/pub/weather/status.h", "#define OTHER 2\n")
        with self.assertRaisesRegex(ValueError, "weather/status.h.*collides"):
            resolve(self.path, self.sdk)
