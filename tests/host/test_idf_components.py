"""Exercise the ESP-IDF planning boundary without requiring a target compiler."""
import json
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

from xplat_engine.backends.native import components
from xplat_engine.backends.native.configuration import kconfig_values
from xplat_engine.build.frozen import stage_plan
from xplat_engine.resolver import resolve


ROOT = Path(__file__).resolve().parents[2]


class ComponentPlan(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        self.app = self.root / "outside"
        shutil.copytree(ROOT / "examples/native/esp32s3", self.app)
        self.project = self.app / "project.json"
        self.module = self.app / "gateway/component.json"

    def change(self, path, **values):
        data = json.loads(path.read_bytes())
        path.write_text(json.dumps({**data, **values}))

    def test_generated_graph_and_input_drift(self):
        (self.app / "defaults").write_text("CONFIG_FREERTOS_HZ=100\n")
        self.change(self.project, esp_idf={"defaults": "defaults"})
        self.change(self.module, esp_idf={"priv_requires": ["nvs_flash"]})
        plan, paths = resolve(self.project, ROOT)
        stage = self.root / "stage"
        project = stage / "native-project"
        project.mkdir(parents=True)
        roots = {"platform": ROOT, "project": self.app}
        stage_plan(plan, paths, roots, stage, 0)
        components.write_project(plan, stage, {"python": "python3"}, [])
        main = (project / "main/CMakeLists.txt").read_text()
        self.assertIn("nvs_flash", main)
        self.assertIn("xp_link_codec", main)
        self.assertNotIn("xplat_link.c", main)
        link = (project / "components/xp_link_codec/CMakeLists.txt").read_text()
        self.assertIn("xp_contract_io", link)
        self.assertIn("xplat_link.c", link)
        self.assertNotIn("nvs_flash", link)
        self.assertIn("CONFIG_FREERTOS_HZ=100", (project / "sdkconfig.defaults").read_text())
        (self.app / "defaults").write_text("CONFIG_FREERTOS_HZ=200\n")
        with self.assertRaisesRegex(ValueError, "digest changed: project/defaults"):
            stage_plan(plan, None, roots, self.root / "retry", 0)

    def test_reject_ambiguous_role_or_missing_header(self):
        self.change(self.module, esp_idf={"requires": ["bus"], "priv_requires": ["bus"]})
        with self.assertRaisesRegex(ValueError, "public and private"):
            resolve(self.project, ROOT)
        self.change(self.module, esp_idf={"requires": ["bus)"]})
        with self.assertRaisesRegex(ValueError, "dependency"):
            resolve(self.project, ROOT)
        self.change(self.module, esp_idf={"kconfig": "missing"})
        with self.assertRaisesRegex(ValueError, "missing regular file"):
            resolve(self.project, ROOT)

    def test_duplicate_config_is_not_last_writer_wins(self):
        path = self.root / "defaults"
        path.write_text("# CONFIG_X is not set\nCONFIG_X=y\n")
        with self.assertRaisesRegex(ValueError, "duplicate.*CONFIG_X"):
            kconfig_values(path)

    def test_managed_edges_have_header_and_link_owners(self):
        from xplat_engine.backends.inputs import compiler_inputs, check_symbol_dependencies
        part = lambda key, deps: dict(sources=[key + ".c"], headers=[key + ".h"], requires=deps, priv_requires=[])
        plan = {"modules": ["lib", "app"], "module_graph": {"lib": [], "app": ["lib"]},
                "application": "app", "packages": {"lib": part("lib", []), "app": part("app", [])},
                "esp_idf": {"components": {"main": part("app", ["a__b"]), "xp_lib": part("lib", [])},
                            "managed": {"a__b": part("a", ["b__c"]), "b__c": part("b", [])}},
                "headers": ["lib.h", "app.h", "a.h", "b.h"], "sources": ["lib.c", "app.c", "a.c", "b.c"]}
        access = compiler_inputs(plan, self.root)
        self.assertNotIn(self.root / "a.h", access["lib.c"])
        self.assertNotIn(self.root / "app.h", access["b.c"])
        self.assertIn(self.root / "b.h", access["app.c"])
        check_symbol_dependencies(plan, [("b.c", "encode", "strong"), ("a.c", "encode", "U")])
        with self.assertRaisesRegex(ValueError, "without a dependency"):
            check_symbol_dependencies(plan, [("a.c", "encode", "strong"), ("lib.c", "encode", "U")])

    def test_private_headers_belong_only_to_the_declaring_component(self):
        from xplat_engine.backends.inputs import compiler_inputs
        plan = {"modules": ["lib", "mid", "app"], "module_graph": {"lib": [], "mid": ["lib"], "app": ["mid"]},
                "packages": {"lib": dict(sources=["lib.c"], headers=["private/internal/lib.h", "include/api.h"]),
                             "mid": dict(sources=["mid.c"], headers=[]), "app": dict(sources=["app.c"], headers=[])},
                "esp_idf": {"components": {"xp_lib": {"priv_include_dirs": ["private"]}}},
                "application": "app", "headers": ["private/internal/lib.h", "include/api.h"],
                "sources": ["lib.c", "mid.c", "app.c", "generated/bindings.c"]}
        access = compiler_inputs(plan, self.root)
        for source in plan["sources"]:
            with self.subTest(source=source):
                self.assertEqual(self.root / "private/internal/lib.h" in access[source], source == "lib.c")
                self.assertIn(self.root / "include/api.h", access[source])

    def test_managed_private_implementation_header_is_not_exported(self):
        from xplat_engine.backends.inputs import compiler_inputs
        from xplat_engine.backends.native.input_audit import managed_exports
        vendor = self.root / "deps/a__lib"
        wrapper = self.root / "native-project/components/a__lib"
        (vendor / "include").mkdir(parents=True)
        wrapper.mkdir(parents=True)
        (wrapper / "include").symlink_to(vendor / "include", target_is_directory=True)
        headers = ["deps/a__lib/private.h", "deps/a__lib/include/api.h"]
        plan = {"modules": ["app"], "application": "app", "module_graph": {"app": []},
                "packages": {"app": {"headers": [], "sources": ["app.c"]}},
                "esp_idf": {"components": {"main": {"requires": [], "priv_requires": ["a__lib"]}},
                            "managed": {"a__lib": {"root": "deps/a__lib", "headers": headers, "sources": ["lib.c"],
                                                   "requires": [], "priv_requires": []}}},
                "headers": headers, "sources": ["app.c", "lib.c"]}

        def access(paths):
            row = {"build_component_info": {"a__lib": {"include_dirs": paths}}}
            (self.root / "project_description.json").write_text(json.dumps(row))
            exports = managed_exports(plan, self.root, self.root)
            return compiler_inputs(plan, self.root, managed_exports=exports)

        result = access(["include"])
        self.assertNotIn(vendor / "private.h", result["app.c"])
        self.assertIn(vendor / "include/api.h", result["app.c"])
        self.assertIn(vendor / "private.h", result["lib.c"])
        self.assertIn(vendor / "private.h", access(["."])["app.c"])
        self.assertNotIn(vendor / "include/api.h", access([])["app.c"])
        with self.assertRaisesRegex(ValueError, "include escapes"):
            access([".."])

    def test_registry_edges_must_reproduce_the_vendor_manifest(self):
        from xplat_engine.model.idf import _vendor_edges
        url = "https://components.espressif.com"
        manifest = {"dependencies": {"sensor": {"version": "^1.2.0", "public": True}, "idf": ">=5.2"}}
        sensor = dict(name="espressif/sensor", version="^1.2.0", require="public", registry_url=url)
        sdk = dict(name="idf", version=">=5.2", require="private")
        rows = {"espressif/sensor": {"source": {"type": "service", "registry_url": url + "/"}}, "idf": {}}

        def edges(*dependencies):
            return _vendor_edges("espressif/panel", {"dependencies": list(dependencies)}, rows, manifest)

        self.assertEqual(edges(sensor, sdk), {"requires": ["espressif__sensor"], "priv_requires": []})
        for changes in [{"version": "^1.1.0"}, {"require": "private"}, {"registry_url": "https://example.invalid"},
                        {"rules": [{"if": "target == esp32c3"}]}]:
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                edges(dict(sensor, **changes), sdk)
        for deps in [(sdk,), (sensor, sdk, sensor), (sensor, dict(sdk, version=">=4.4"))]:
            with self.subTest(deps=deps), self.assertRaises(ValueError):
                edges(*deps)
        rows["espressif/sensor"]["source"]["registry_url"] = "https://changed.example.com"
        with self.assertRaisesRegex(ValueError, "registry differs"):
            edges(sensor, sdk)

    def test_unsupported_manager_sources_stop_before_native_probe(self):
        from xplat_engine.build.idf import prepare_components
        request = self.root / "idf_component.yml"
        for key in ("git", "path", "override_path", "rules", "matches"):
            request.write_text(json.dumps({"dependencies": {"acme/touch": {"version": "1.0.0", key: "value"}}}))
            with self.subTest(key=key), patch("xplat_engine.build.idf.probe") as probe:
                with self.assertRaisesRegex(ValueError, key):
                    prepare_components(request, "esp32c3", self.root / "stage")
                probe.assert_not_called()

    def test_explicit_sdk_selection_and_incomplete_offline_cache(self):
        from xplat_engine.build.idf import _select, prepare_components
        with patch.dict("os.environ", {"XPLAT_SDK_HOME": str(self.root / "registry")}):
            with self.assertRaisesRegex(ValueError, "--sdk"):
                _select("esp32s3", None)
            with self.assertRaisesRegex(ValueError, "does not support"):
                _select("esp32c3", "esp-idf@5.4.2")
            config = _select("esp32c3", None)
            self.assertEqual(config, _select("esp32c3", "esp-idf@5.5.6"))
            cache = self.root / "deps"
            cache.mkdir()
            dest = self.root / "restored"
            manifest = self.root / "request.yml"
            manifest.write_text('dependencies: {sensor: "1.0.0"}')
            (cache / "managed.json").write_text(json.dumps(dict(
                schema=2, target="esp32", sdk_commit=config["sdk_commit"], metadata={}, components={})))
            with patch("xplat_engine.build.idf.probe") as probe:
                with self.assertRaisesRegex(ValueError, "different chip"):
                    prepare_components(manifest, "esp32c3", dest, cache=cache)
                self.assertFalse(dest.exists())
                (cache / "link").symlink_to(manifest)
                with self.assertRaisesRegex(ValueError, "invalid cache input"):
                    prepare_components(manifest, "esp32c3", dest, cache=cache)
                self.assertFalse(dest.exists())
                probe.assert_not_called()

    def test_offline_registry_metadata_and_bytes(self):
        import hashlib
        from xplat_engine.model.idf import verify_metadata, verify_registry
        files = {}
        checks = []
        identity = hashlib.sha256()
        for file in ["CMakeLists.txt", "LICENSE", "lib.c"]:
            (self.root / file).write_text(file)
            files[file] = hashlib.sha256(file.encode()).hexdigest()
            identity.update((file + files[file]).encode())
            checks.append(dict(path=file, size=len(file), hash=files[file]))
        (self.root / "CHECKSUMS.json").write_text(json.dumps(
            dict(files=checks, version="1.0", algorithm="sha256", created_at="fixture")))
        (self.root / ".component_hash").write_text(identity.hexdigest())
        for file in ["CHECKSUMS.json", ".component_hash"]:
            files[file] = hashlib.sha256((self.root / file).read_bytes()).hexdigest()
        vendor = dict(component_hash=identity.hexdigest(), source=dict(type="service", registry_url="https://example.org"),
                      version="1.2.3")
        row = dict(vendor, sources=["lib.c"], files=files, licenses=["LICENSE"], requires=[], priv_requires=[])
        edges = dict(requires=[], priv_requires=[])
        row["cmake"] = edges
        verify_metadata("a__b", row, vendor, edges)
        verify_registry(self.root, row)
        for changes in [dict(version="2.0.0"), dict(source={}), dict(licenses=["lib.c"]), dict(requires=["esp_timer"]), dict(requires=[{}])]:
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                verify_metadata("a__b", dict(row, **changes), vendor, edges)
        files["lib.c"] = "0" * 64
        with self.assertRaisesRegex(ValueError, "checksums differ"):
            verify_registry(self.root, row)

    def test_product_cannot_override_physical_default_or_unknown_disabled_symbol(self):
        from xplat_engine.backends.native.configuration import check_idf_config, merged_defaults
        (self.root / "base").write_text("CONFIG_LIMIT=0x10\n")
        (self.root / "board").write_text("CONFIG_LIMIT=0x10\n")
        (self.root / "feature").write_text("CONFIG_LIMIT=40\n")
        layers = [{"owner": owner, "file": file} for owner, file in (
            ("kconfig", "base"), ("board_defaults", "board"), ("product", "feature"))]
        plan = {"esp_idf": {"layers": layers, "partitions": None, "overrides": ["CONFIG_LIMIT"]}}
        with self.assertRaisesRegex(ValueError, "board_defaults"):
            merged_defaults(plan, self.root)
        layers.pop(1)
        self.assertEqual(merged_defaults(plan, self.root)["CONFIG_LIMIT"], 40)
        layers.pop()
        plan["esp_idf"]["overrides"] = []
        self.assertEqual(merged_defaults(plan, self.root, literals=True)["CONFIG_LIMIT"], "0x10")
        (self.root / "base").write_text("# CONFIG_UNKNOWN is not set\n")
        (self.root / "native-project").mkdir()
        (self.root / "native-project/sdkconfig").write_text("")
        with self.assertRaisesRegex(ValueError, "unknown Kconfig symbol"):
            check_idf_config(plan, self.root, [])

    def test_vendor_public_dependency_key_order_is_not_semantic(self):
        from xplat_engine.model.idf import _project_requirements
        # IDF 5.5.6 ManifestManager and ProjectRequirements for both requests.
        solution = dict(manifest_hash="17ee5b0ed82bc970361161b942cfa9cdf77e30cf35aab62b50e02204bcba0181",
                        direct_dependencies=["espressif/qrcode"])
        rows = {"espressif/qrcode": dict(version="0.2.0")}
        request = self.root / "request.json"
        for constraint in [dict(public=True, version="==0.2.0"), dict(version="==0.2.0", public=True)]:
            request.write_text(json.dumps({"dependencies": {"espressif/qrcode": constraint}}))
            _project_requirements(request, solution, rows)
            with self.assertRaisesRegex(ValueError, "direct edges"):
                _project_requirements(request, dict(solution, direct_dependencies=[]), rows)
        with self.assertRaisesRegex(ValueError, "hash mismatch"):
            _project_requirements(request, dict(solution, manifest_hash="0" * 64), rows)
        with self.assertRaisesRegex(ValueError, "version mismatch"):
            _project_requirements(request, solution, {"espressif/qrcode": dict(version="0.3.0")})
