"""Exercise a consumer's project from a directory outside the platform checkout."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

CLI = Path(__file__).resolve().parents[1] / "xplat.py"


class CompositionCLITests(unittest.TestCase):
    def invoke(self, directory, *args, success=True):
        result = subprocess.run([sys.executable, CLI, *args], cwd=directory, capture_output=True, text=True)
        self.assertEqual(result.returncode == 0, success, result.stdout + result.stderr)
        return result

    def test_consumer_composes_and_switches_providers(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp) / "instrument"
            self.invoke(temp, "init", folder, "--template", "component")
            project_file = folder / "project.json"
            project = json.loads(project_file.read_text())
            self.assertEqual(project["name"], "instrument")
            for provider in ("crc.bitwise", "crc.nibble"):
                project["providers"]["checksum.crc16"] = provider
                project_file.write_text(json.dumps(project))
                self.invoke(folder, "configure", "--target", "host", "--profile", "host")
                self.invoke(folder, "test", "--target", "host", "--profile", "host", "--locked")
                self.invoke(folder, "package", "--target", "host", "--profile", "host", "--locked")
                generation = folder / "build/host/current"
                self.assertTrue((generation / "instrument.zip").is_file())
                plan = json.loads((generation / "composition.json").read_bytes())
                self.assertEqual(plan["providers"]["checksum.crc16"], provider)
                self.assertIn(provider, plan["modules"])
                self.assertFalse(({"crc.bitwise", "crc.nibble"} - {provider}) & set(plan["modules"]))
            refusal = self.invoke(folder, "configure", "--profile", "nano", success=False)
            self.assertIn("lookup_table", refusal.stderr)

    def test_template_preserves_existing_files_and_validates_name(self):
        with tempfile.TemporaryDirectory() as temp:
            work = Path(temp)
            protected = work / "application.c"
            protected.write_text("consumer content")
            self.invoke(work, "init", "--template", "component", success=False)
            self.assertEqual(list(work.iterdir()), [protected])
            project = work / "project"
            self.invoke(work, "init", project, "--template", "component", "--name", "invalid name", success=False)
            self.assertFalse(project.exists())
            project.mkdir()
            self.invoke(project, "init", ".", "--template", "component", "--name", "consumer")
            self.assertTrue((project / "project.json").is_file())
            self.invoke(project, "build", "--target", "host", "--runtime", success=False)
