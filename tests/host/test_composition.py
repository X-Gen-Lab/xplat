import hashlib
import json
from pathlib import Path
import shutil
import tempfile
import unittest

from xplat_engine.model.manifest import read_document
from xplat_engine.resolver import resolve


class CompositionTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.platform = self.base / "platform"
        self.project = self.base / "consumer outside SDK"
        self.request = self.project / "project.json"
        self.config = dict(schema=2, name="controller", target="host", profile="tiny",
                           application="app", manifests=[], providers={})
        self.write(self.platform / "platform/profiles/tiny.json", dict(schema=1, id="tiny", allows=[]))
        self.write(self.platform / "platform/profiles/host.json", dict(schema=1, id="host", allows=["heap"]))

        for target in ("host", "avr", "g474-bare"):
            self.write(self.platform / f"platform/targets/{target}.json",
                       dict(schema=1, kind="target", id=target, board="test-board", domain="test",
                            image="app", backend="gnu", config={}, test={"executor": None}))

    @staticmethod
    def write(path, value):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(value), encoding="utf-8")

    def module(self, name, *, in_sdk=False, kind="component", **options):
        root = self.platform if in_sdk else self.project
        directory = root / name
        directory.mkdir(parents=True, exist_ok=True)
        for suffix in ("c", "h"):
            (directory / f"{name}.{suffix}").write_text(f"/* {name} */\n")
        manifest = dict(schema=2, id=name, kind=kind, version="1.0.0",
                        dependencies=[], provides={}, requires={}, uses=[],
                        sources=[name + ".c"], headers=[name + ".h"])
        manifest.update(options)
        self.write(directory / "module.json", manifest)
        self.config["manifests"].append(("@xplat/" if in_sdk else "") + f"{name}/module.json")
        return directory / "module.json"

    def run_plan(self):
        self.write(self.request, self.config)
        return resolve(self.request, self.platform)

    def rejects(self, *details):
        with self.assertRaises(ValueError) as raised:
            self.run_plan()
        for detail in details:
            self.assertIn(detail, str(raised.exception))

    def test_external_application_resolves_transitive_components_and_multi_contract_provider(self):
        self.module("app", dependencies=["service"], requires={"time.now": 1})
        self.module("service", in_sdk=True, requires={"checksum.crc": 2})
        self.module("crc", in_sdk=True, kind="provider", dependencies=["codec"],
                    provides={"checksum.crc": 2, "time.now": 1})
        self.module("codec", in_sdk=True)
        self.module("unused", uses=["heap"], requires={"os.thread": 7})
        plan, paths = self.run_plan()
        self.assertEqual(plan["modules"], ["codec", "crc", "service", "app"])
        self.assertEqual(plan["providers"], {"time.now": "crc", "checksum.crc": "crc"})
        self.assertEqual((plan["name"], plan["target"], plan["profile"]), ("controller", "host", "tiny"))
        self.assertEqual(set(plan["sources"]), {"project/app/app.c", "platform/service/service.c",
                                                "platform/crc/crc.c", "platform/codec/codec.c"})
        self.assertEqual(set(plan["headers"]), {key[:-1] + "h" for key in plan["sources"]})
        self.assertEqual(set(paths), set(plan["inputs"]))
        self.assertEqual(set(paths), set(plan["sources"]) | set(plan["headers"]) | {
            "project/project.json", "platform/platform/targets/host.json", "platform/platform/profiles/tiny.json", "project/app/module.json",
            "platform/service/module.json", "platform/crc/module.json", "platform/codec/module.json",
            "project/unused/module.json"})
        for key, path in paths.items():
            self.assertTrue(path.is_absolute())
            self.assertEqual(plan["inputs"][key], hashlib.sha256(path.read_bytes()).hexdigest())
        self.assertNotIn(str(self.base), json.dumps(plan))
        # A move of the entire project and SDK, or an edit to unused C, preserves the lock.
        moved = self.base.parent / (self.base.name + "-moved")
        self.addCleanup(shutil.rmtree, moved)
        shutil.copytree(self.base, moved)
        (moved / self.project.name / "unused/unused.c").write_text("/* changed */")
        self.assertEqual(plan, resolve(moved / self.project.name / self.request.name, moved / "platform")[0])
        (self.platform / "crc/crc.h").write_text("/* new contract */")
        self.assertNotEqual(plan["inputs"], self.run_plan()[0]["inputs"])

    def test_profile_filters_provider_before_binding_and_rejects_pinned_forbidden_provider(self):
        self.module("app", requires={"memory.pool": 1})
        self.module("static", kind="provider", provides={"memory.pool": 1})
        self.module("dynamic", kind="provider", provides={"memory.pool": 1}, uses=["heap"])
        self.assertEqual(self.run_plan()[0]["modules"], ["static", "app"])
        self.config["providers"] = {"memory.pool": "dynamic"}
        self.rejects("app", "memory.pool", "dynamic", "heap", "tiny")
        self.config.update(profile="host", providers={})
        self.rejects("app", "memory.pool", "static", "dynamic")
        self.config["providers"] = {"memory.pool": "dynamic"}
        self.assertEqual(self.run_plan()[0]["modules"], ["dynamic", "app"])

    def test_ambiguity_precedes_transitive_policy_checks(self):
        self.module("app", requires={"clock": 1})
        self.module("flat", kind="provider", provides={"clock": 1})
        self.module("indirect", kind="provider", provides={"clock": 1}, dependencies=["worker"])
        self.module("worker", uses=["threads"])
        self.rejects("app", "ambiguous", "clock", "flat", "indirect")
        self.config["providers"] = {"clock": "indirect"}
        self.rejects("worker", "threads", "tiny")

    def test_conflicting_exports_of_two_selected_providers(self):
        self.module("app", requires={"adc.read": 1, "pwm.write": 1})
        self.module("first", kind="provider", provides={"adc.read": 1, "time.now": 1})
        self.module("second", kind="provider", provides={"pwm.write": 1, "time.now": 2})
        self.rejects("time.now", "first", "second")

    def test_incompatible_requirement_on_same_contract_reports_both_owners(self):
        self.module("app", dependencies=["service"], requires={"timer": 1})
        self.module("service", requires={"timer": 2})
        self.module("p1", kind="provider", provides={"timer": 1})
        self.module("p2", kind="provider", provides={"timer": 2})
        self.rejects("timer", "app", "service")

    def test_capability_cycle_reports_members_and_missing_dependency_identifies_owner(self):
        self.module("app", requires={"clock": 1})
        self.module("clock", kind="provider", provides={"clock": 1}, dependencies=["app"])
        self.rejects("cycle", "app", "clock")
        self.config["manifests"].clear()
        self.module("app", dependencies=["absent"])
        self.rejects("app", "absent")

    def test_missing_capability_major_and_unreachable_pin(self):
        self.module("app", requires={"clock": 1})
        self.module("wrong", kind="provider", provides={"clock": 2})
        self.rejects("app", "clock", "1")
        self.module("right", kind="provider", provides={"clock": 1})
        self.config["providers"] = {"typo": "right"}
        self.rejects("typo")
        self.config["providers"] = {"clock": "missing"}
        self.rejects("app", "clock", "missing")

    def test_component_must_be_compatible_with_profile(self):
        self.module("app", dependencies=["worker"])
        self.module("worker", uses=["threads"])
        self.rejects("worker", "threads", "tiny")

    def test_manifest_relative_paths_in_same_root_and_duplicate_sources(self):
        self.module("app", dependencies=["domain"], sources=["../shared.c"])
        self.module("domain", sources=["../shared.c"])
        (self.project / "shared.c").write_text("int global;")
        self.rejects("shared.c", "app", "domain")
        self.config["manifests"].clear()
        self.module("app", sources=["../shared.c"])
        self.assertEqual(self.run_plan()[0]["sources"], ["project/shared.c"])

    def test_symlink_escape_manifest_escape_and_absolute_source_are_rejected(self):
        self.module("app")
        escaped = self.project / "app/app.c"
        escaped.unlink()
        escaped.symlink_to(self.platform / "platform/profiles/tiny.json")
        self.rejects("app", "app.c")
        self.config["manifests"] = ["../platform/platform/profiles/tiny.json"]
        self.rejects("../platform")
        self.config["manifests"].clear()
        escaped.unlink()
        self.module("app", sources=["C:/bad.c"])
        self.rejects("app", "C:/bad.c")

    def test_global_header_exports_reject_different_files_with_the_same_basename(self):
        self.module("app", dependencies=["domain"], headers=["settings.h"])
        self.module("domain", headers=["settings.h"])
        for name in ("app", "domain"):
            (self.project / name / "settings.h").write_text("/* settings */")
        self.rejects("project/app/settings.h", "project/domain/settings.h")
        self.config["manifests"].clear()
        self.module("app", dependencies=["domain"], headers=["../domain/settings.h"])
        self.module("domain", headers=["settings.h"])
        self.assertEqual(self.run_plan()[0]["headers"], ["project/domain/settings.h"])

    def test_manifest_schema_owner_duplicate_and_bad_contract_majors(self):
        self.module("app", requires={"clock": True})
        self.rejects("app", "clock")
        self.config["manifests"].clear()
        self.module("app")
        self.module("app", in_sdk=True)
        self.rejects("app", "project/app/module.json", "platform/app/module.json")

    def test_overrides_effective_tuple_and_component_can_supply_capability(self):
        self.module("app", requires={"adc.triggered_sampling": 1})
        self.module("sensor", provides={"adc.triggered_sampling": 1}, uses=["lookup_table"])
        self.write(self.platform / "platform/profiles/nano.json", dict(schema=1, id="nano", allows=["lookup_table"]))
        self.write(self.request, self.config)
        for target in ("avr", "g474-bare"):
            plan, _ = resolve(self.request, self.platform, target=target, profile="nano")
            self.assertEqual((plan["target"], plan["profile"]), (target, "nano"))
            self.assertEqual(plan["modules"], ["sensor", "app"])
            self.assertIn("platform/platform/profiles/nano.json", plan["inputs"])
            self.assertNotIn("platform/platform/profiles/tiny.json", plan["inputs"])
        self.rejects("sensor", "lookup_table", "tiny")
        with self.assertRaisesRegex(ValueError, "unknown-cpu"):
            resolve(self.request, self.platform, target="unknown-cpu")

    def test_yaml_loads_safely_with_nested_duplicate_key_rejection(self):
        try:
            import yaml
        except ImportError:
            self.skipTest("PyYAML optional")
        doc = self.module("app")
        yaml_path = doc.with_suffix(".yaml")
        yaml_path.write_text(yaml.safe_dump(json.loads(doc.read_text())))
        self.config["manifests"] = ["app/module.yaml"]
        self.assertEqual(self.run_plan()[0]["modules"], ["app"])
        yaml_path.write_text("requires:\n  clock: 1\n  clock: 2\n")
        with self.assertRaisesRegex(ValueError, "duplicate.*clock"):
            read_document(yaml_path)
        for malformed in ("!!python/name:builtins.print", "!!map [element]"):
            yaml_path.write_text(malformed)
            with self.assertRaises(ValueError):
                read_document(yaml_path)

    def test_duplicate_json_keys_are_rejected(self):
        manifest = self.module("app")
        raw = manifest.read_text()
        manifest.write_text(raw.replace('"id": "app"', '"id": "app", "id": "shadow"'))
        self.rejects("app/module.json", "duplicate JSON key")


if __name__ == "__main__":
    unittest.main()
