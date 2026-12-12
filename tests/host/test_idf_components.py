"""Exercise the ESP-IDF planning boundary without requiring a target compiler."""
import json
from pathlib import Path
import shutil
import tempfile
import unittest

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
