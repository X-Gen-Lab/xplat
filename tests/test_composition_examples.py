"""Run identical CRC contracts and an external product against both providers."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "examples/composition"
CRC_CONTRACT = ROOT / "platform/contracts/service/crc16"


class CompositionExampleTest(unittest.TestCase):
    def test_standalone_crc_contract(self):
        with tempfile.TemporaryDirectory() as work:
            executable = Path(work) / "contract"
            for provider in ("bitwise", "nibble"):
                with self.subTest(provider=provider):
                    command = ["cc", "-std=c99", "-Wall", "-Wextra", "-Werror",
                               "-pedantic", "-Os", "-I", CRC_CONTRACT]
                    if provider == "bitwise":
                        command.extend(["-I", ROOT / "platform/components/foundation.crc16/include"])
                    command.extend([ROOT / f"platform/providers/service/checksum/{provider}/src/crc16.c",
                                    CRC_CONTRACT / "tests/contract.c",
                                    "-o", executable])
                    subprocess.run(command, check=True)
                    subprocess.run([executable], check=True)

    def test_external_application_build(self):
        with tempfile.TemporaryDirectory() as work:
            external = Path(work) / "consumer"
            shutil.copytree(EXAMPLE, external)
            project = external / "project.json"
            config = json.loads(project.read_text())
            for provider in ("crc.bitwise", "crc.nibble"):
                with self.subTest(provider=provider):
                    config["providers"]["checksum.crc16"] = provider
                    project.write_text(json.dumps(config))
                    out = Path(work) / provider
                    cli = [sys.executable, ROOT / "xplat.py"]
                    options = ["--project", project, "--out-dir", out]
                    subprocess.run([*cli, "configure", *options], check=True, cwd=external)
                    subprocess.run([*cli, "build", *options, "--locked"], check=True,
                                   cwd=external)
                    app = out / "current/app.elf"
                    subprocess.run([app], check=True, cwd=external)
                    symbols = subprocess.check_output(["nm", app], text=True)
                    names = {line.split()[-1] for line in symbols.splitlines() if line.strip()}
                    self.assertIn("xplat_checksum_crc16_update", names)
                    self.assertIn("telemetry_reading_crc", names)
                    self.assertEqual("crc16_nibbles" in names, provider == "crc.nibble")


if __name__ == "__main__":
    unittest.main()
