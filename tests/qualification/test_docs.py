"""Exercise the Git-indexed search site and broken local links in a tiny repository."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parents[2] / "engineering/documentation/build_docs.py"


@unittest.skipUnless(shutil.which("pandoc") and shutil.which("dot"), "docs job installs Pandoc and Graphviz")
class OfflineDocsTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.repo = Path(temporary.name) / "repo"
        self.out = Path(temporary.name) / "site"
        self.repo.mkdir()
        subprocess.run(["git", "init", "-q"], cwd=self.repo, check=True)
        (self.repo / "docs").mkdir()
        (self.repo / "README.md").write_text("# Guide\n\n[Device](docs/设备.md#接口)\n")
        (self.repo / "docs/设备.md").write_text(
            '# 设备\n\n## 接口\n\n静态分配\n\n```mermaid\nflowchart LR\n  A["配置"] --> B["链接"]\n```\n')
        (self.repo / "ignored.md").write_text("# Private scratch\n")
        subprocess.run(["git", "add", "README.md", "docs"], cwd=self.repo, check=True)
        subprocess.run(["git", "-c", "user.name=Docs", "-c", "user.email=docs@example.invalid",
                        "commit", "-qm", "fixture"], cwd=self.repo, check=True)

    def build(self):
        return subprocess.run([sys.executable, str(SCRIPT), "--repo", str(self.repo),
                               "--out", str(self.out)], capture_output=True, text=True)

    def test_offline_unicode_search_links_and_diagram(self):
        result = self.build()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('href="docs/%E8%AE%BE%E5%A4%87.html#', (self.out / "index.html").read_text())
        self.assertIn("<svg", (self.out / "docs/设备.html").read_text())
        script = (self.out / "search-index.js").read_text()
        index = json.loads(script.removeprefix("window.xplatPages = ").removesuffix(";\n"))
        self.assertTrue(any("静态分配" in page["text"] for page in index))
        self.assertFalse(any("Private scratch" in page["text"] for page in index))
        self.assertEqual(self.build().returncode, 0)

    def test_historical_records_remain_raw_link_targets(self):
        relative = "engineering/records/historical.md"
        record = self.repo / relative
        record.parent.mkdir(parents=True)
        record.write_text("# Observation archived verbatim\n\n[Original relative target](../../old-location.md)\n")
        (self.repo / "README.md").write_text(f"# Guide\n\n[Archived record]({relative})\n")
        subprocess.run(["git", "add", relative, "README.md"], cwd=self.repo, check=True)
        revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=self.repo, text=True).strip()

        result = self.build()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(f"/blob/{revision}/{relative}", (self.out / "index.html").read_text())
        self.assertFalse((self.out / "engineering/records/historical.html").exists())
        self.assertNotIn("Observation archived verbatim", (self.out / "search-index.js").read_text())

    def test_live_schema_and_cli_reference_and_help_restriction(self):
        (self.repo / "platform/schemas").mkdir(parents=True)
        schema = {"title": "Demo schema", "properties": {"kind": {"const": "rule"}}, "required": ["liveField"]}
        schema_path = self.repo / "platform/schemas/example.schema.json"
        schema_path.write_text(json.dumps(schema))
        (self.repo / "xplat.py").write_text("print('Usage from this checkout')\n")
        subprocess.run(["git", "add", "platform/schemas", "xplat.py"], cwd=self.repo, check=True)
        page = self.repo / "README.md"
        page.write_text("# Guide\n\n```xplat-schemas\nplatform/schemas/example.schema.json\n```\n"
                        "\n```xplat-cli-help\nxplat --help\n```\n")
        result = self.build()
        self.assertEqual(result.returncode, 0, result.stderr)
        rendered = (self.out / "index.html").read_text()
        self.assertIn("liveField", rendered)
        self.assertIn("Usage from this checkout", rendered)
        self.assertIn("Usage from this checkout", (self.out / "search-index.js").read_text())
        page.write_text("# Guide\n\n```xplat-cli-help\nxplat build\n```\n")
        self.assertIn("invalid CLI help reference", self.build().stderr)
        self.assertEqual((self.out / "index.html").read_text(), rendered)

    def test_overlapping_pages_and_external_images_fail_without_overwriting(self):
        index_page = self.repo / "index.md"
        index_page.write_text("# Reserved by the README")
        subprocess.run(["git", "add", "index.md"], cwd=self.repo, check=True)
        self.assertIn("both render to index.html", self.build().stderr)
        subprocess.run(["git", "rm", "-f", "index.md"], cwd=self.repo, check=True, capture_output=True)
        (self.repo / "README.md").write_text("# Guide\n\n![image](https://example.invalid/diagram.png)\n")
        self.assertIn("offline images must be checked into", self.build().stderr)
        self.assertFalse(self.out.exists())

    def test_broken_anchor_file_or_untracked_file_fails_with_origin(self):
        for target in ("docs/设备.md#错误", "missing.md", "ignored.md", "../outside.md"):
            with self.subTest(target=target):
                (self.repo / "README.md").write_text(f"# Guide\n\n[link]({target})\n")
                result = self.build()
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("README.md", result.stderr)
                self.assertIn(target, result.stderr)
                self.assertFalse(self.out.exists())


if __name__ == "__main__":
    unittest.main()
