"""Only selected providers may add modules to a matching source SDK."""
import copy
import json
from pathlib import Path
import tempfile
import unittest

from xplat_engine.catalog.modules import validate_module
from xplat_engine.model.manifest import ProjectError
from xplat_engine.resolver import resolve
from xplat_engine.resolver.source_sdk import _cube_selection

ROOT = Path(__file__).resolve().parents[2]


def module():
    return dict(kind="provider", id="serial", schema=2, version="1.0.0", sources=[], headers=[],
                requires={}, provides={"device.serial": 1}, dependencies=[], uses=[],
                source_sdk={"adapter": "stm32cube", "modules": {"hal": ["uart"]}})


class ProviderModules(unittest.TestCase):
    def test_cube_requests_are_merged_once_without_mutating_the_target(self):
        target = {"hal": ["adc", "uart"], "ll": ["tim"]}
        before = copy.deepcopy(target)
        selections = {"a": {"hal": ["uart", "spi"]}, "b": {"ll": ["adc"]}}
        self.assertEqual(_cube_selection(target, selections),
                         {"hal": ["adc", "spi", "uart"], "ll": ["adc", "tim"]})
        self.assertEqual(target, before)
        with self.assertRaisesRegex(ValueError, "unsupported Cube SDK group"):
            _cube_selection(target, {"bad": {"native": ["uart"]}})

    def test_provider_exclusivity_and_schema(self):
        self.assertEqual(validate_module(module(), "good"), "serial")
        for update in ({"kind": "component"}, {"esp_idf": {}},
                       *({"source_sdk": {"adapter": "stm32cube", "modules": m}}
                         for m in ({}, {"hal": []}, {"hal": ["uart", "uart"]}, {"hal": ["../bad"]}))):
            with self.subTest(update=update), self.assertRaises(ProjectError):
                validate_module(dict(module(), **update), "bad")

    def test_unselected_provider_has_no_effect_and_foreign_sdk_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "provider.json").write_text(json.dumps(module()))
            app = dict(module(), kind="component", id="app", sources=["app.c"], provides={})
            del app["source_sdk"]
            (root / "app.c").write_text("int main(void) { return 0; }\n")
            (root / "app.json").write_text(json.dumps(app))
            project = root / "project.json"
            values = dict(schema=2, name="client", target="host", profile="standard", application="app",
                          manifests=["provider.json", "app.json"], providers={})
            project.write_text(json.dumps(values))
            self.assertNotIn("serial", resolve(project, ROOT)[0]["modules"])
            app["requires"] = {"device.serial": 1}
            values["providers"] = {"device.serial": "serial"}
            (root / "app.json").write_text(json.dumps(app))
            project.write_text(json.dumps(values))
            with self.assertRaisesRegex(ValueError, "require a source SDK"):
                resolve(project, ROOT)
            bad = module()
            bad["source_sdk"]["adapter"] = "other"
            (root / "provider.json").write_text(json.dumps(bad))
            with self.assertRaisesRegex(ValueError, "incompatible source SDK adapter"):
                resolve(project, ROOT, target="g474-cube")
