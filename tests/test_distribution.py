"""Verify the public wheel, PEP 517 sdist and Git-free source archive boundaries."""
import base64
import csv
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest
import venv
import zipfile

from host.packaging import xplat_dist


ROOT = Path(__file__).resolve().parents[1]
HAVE_BUILD_TOOLS = all(importlib.util.find_spec(name) for name in ("setuptools", "wheel", "pip"))
CANARIES = ("examples/ecosystem/vendor/local-only.c", "examples/communication/build/local-only.log",
            "build/lib/xplat_engine/private.py", "host/src/xplat_engine/unpublished.py")


class DistributionTests(unittest.TestCase):
    @unittest.skipUnless((ROOT / ".git").exists(), "the inventory is maintained in a Git checkout")
    def test_inventory_matches_tracked_host_and_sdk_files(self):
        self.assertEqual(xplat_dist.members(ROOT), xplat_dist.tracked(ROOT))
        readings = json.loads((ROOT / "licenses/SDCC-MCS51-runtime.json").read_text())
        for name, expected in readings["license_texts"].items():
            self.assertEqual(hashlib.sha256((ROOT / "licenses" / name).read_bytes()).hexdigest(), expected)
        record = json.loads((ROOT / "engineering/records/v0.3/xp032/record.json").read_text())
        for version in readings["versions"]:
            self.assertEqual(len(version["objects"]), 8)
            package = version["package_url"].split("/")[-1]
            toolchain = next(row for row in record["toolchains"] if package in row["packages"])
            self.assertEqual(toolchain["packages"][package], version["package_sha256"])
            self.assertEqual(toolchain["artifacts"]["link.map"], version["map_sha256"])

    def test_freertos_source_archive_carries_port_specific_notices(self):
        package = ROOT / "platform/dependencies/cache/FreeRTOS-Kernel-V11.1.0.tar.gz"
        with tarfile.open(package) as archive:
            files = {item.name.split("/", 1)[1]: item for item in archive if item.isfile()}
            esp_port = archive.extractfile(files["portable/ThirdParty/GCC/Xtensa_ESP32/include/port_systick.h"])
            rp_notice = archive.extractfile(files["portable/ThirdParty/GCC/RP2040/LICENSE.md"])
            avr_port = archive.extractfile(files["portable/GCC/AVR32_UC3/exception.S"])
            self.assertIn(b"SPDX-License-Identifier: Apache-2.0", esp_port.read())
            self.assertIn(b"BSD-3-Clause", rp_notice.read())
            self.assertIn(b"MIT AND BSD-3-Clause", avr_port.read())
        apache = "licenses/Apache-2.0.txt"
        self.assertIn(apache, xplat_dist.members(ROOT))
        self.assertEqual(hashlib.sha256((ROOT / apache).read_bytes()).hexdigest(),
                         "cfc7749b96f63bd31c3c42b5c471bf756814053e847c10f3eb003417bc523d30")

    @unittest.skipUnless(HAVE_BUILD_TOOLS, "PEP 517 release test needs setuptools, wheel and pip")
    def test_git_free_source_and_sdist_produce_the_same_installable_wheel(self):
        with tempfile.TemporaryDirectory(prefix="xplat release ") as tmp:
            work = Path(tmp)
            source = work / "source archive"
            names = xplat_dist.members(ROOT)
            for name in [*names, *xplat_dist.BUILD_FILES]:
                dest = source / name
                dest.parent.mkdir(exist_ok=True, parents=True)
                shutil.copy2(ROOT / name, dest)
            for name in CANARIES:
                dest = source / name
                dest.parent.mkdir(exist_ok=True, parents=True)
                dest.write_text("private local material\n")
            (work / "git").write_text("#!/bin/sh\ntouch \"$XPLAT_GIT_PROBE\"\nexit 64\n")
            (work / "git").chmod(0o755)
            probe = work / "git-called"
            env = {k: v for k, v in os.environ.items() if k not in {"PYTHONPATH", "XPLAT_ROOT"}}
            env.update(PATH=str(work) + os.pathsep + env["PATH"], PIP_NO_CACHE_DIR="1", PIP_NO_INDEX="1",
                       PIP_DISABLE_PIP_VERSION_CHECK="1", SOURCE_DATE_EPOCH="315532800", XPLAT_GIT_PROBE=str(probe))

            def run(args, cwd=work, mask=-1):
                res = subprocess.run(args, cwd=cwd, env=env, text=True, capture_output=True, umask=mask)
                self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
                return res.stdout

            sdist_dir = work / "sdist"
            sdist_dir.mkdir()
            build = "from host.packaging.xplat_dist import build_sdist; import sys; build_sdist(sys.argv[1])"
            run([sys.executable, "-c", build, sdist_dir], cwd=source)
            tarball, = sdist_dir.glob("*.tar.gz")
            with tarfile.open(tarball) as ar:
                entries = ar.getmembers()
                self.assertTrue(all((m.uid, m.gid, m.uname, m.gname, m.mtime) ==
                                    (0, 0, "", "", 315532800) for m in entries))
                payload = {entry.name.split("/", 1)[1] for entry in entries if entry.isfile()}
            self.assertEqual(int.from_bytes(tarball.read_bytes()[4:8], "little"), 315532800)
            previous = tarball.read_bytes()
            run([sys.executable, "-c", build, sdist_dir], cwd=source)
            self.assertEqual(tarball.read_bytes(), previous)
            self.assertEqual(payload, set(names) | set(xplat_dist.BUILD_FILES) | {"PKG-INFO", "setup.cfg"})

            wheels = []
            for path, out, mask in ((source, work / "direct", 0o077), (tarball, work / "rebuilt", 0o022)):
                run([sys.executable, "-m", "pip", "wheel", "--no-deps", "--no-build-isolation", "-w", out, path],
                    mask=mask if os.name == "posix" else -1)
                wheel, = out.glob("*.whl")
                wheels.append(wheel)
            self.assertEqual(wheels[0].read_bytes(), wheels[1].read_bytes())
            self.assertFalse(probe.exists(), "a distribution build tried to invoke Git")

            prefix = "host/src/xplat_engine/_platform/"
            payload = {name if name.startswith("host/src/xplat_engine/") else prefix + name: name
                       for name in [*names, *xplat_dist.WHEEL_METADATA_INPUTS]}
            with zipfile.ZipFile(wheels[1]) as pkg:
                self.assertEqual(set(payload), {name for name in pkg.namelist() if ".dist-info/" not in name})
                record, = (name for name in pkg.namelist() if name.endswith(".dist-info/RECORD"))
                checksums = {name: digest for name, digest, _ in csv.reader(io.StringIO(pkg.read(record).decode()))}
                for member, original in payload.items():
                    data = (source / original).read_bytes()
                    self.assertEqual(pkg.read(member), data, original)
                    digest = base64.urlsafe_b64encode(hashlib.sha256(data).digest()).rstrip(b"=").decode()
                    self.assertEqual(checksums[member], "sha256=" + digest, original)

            venv_path = work / "installed"
            venv.EnvBuilder(with_pip=False).create(venv_path)
            python = venv_path / "bin/python"
            run([sys.executable, "-m", "pip", "--python", python, "install", "--no-deps", wheels[1]])
            self.assertIn("at89s52", run([venv_path / "bin/xplat", "target", "list"]))
            run([python, "-I", "-c", "from xplat_engine.backends import gnu, sdcc; import xplat_engine.product"])
            (source / "platform/targets/host.json").unlink()
            result = subprocess.run([sys.executable, "-c", build, sdist_dir], cwd=source, env=env, capture_output=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(b"missing or symbolic distribution input: platform/targets/host.json", result.stderr)
