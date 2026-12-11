import concurrent.futures
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]


class LockedTargetTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.work = Path(work.name)
        self.out = self.work / "with space"
        self.lock = self.out / "target.lock"

    def cli(self, *args, env=None):
        return subprocess.run([sys.executable, ROOT / "xplat.py", *args], cwd=self.work,
                              text=True, capture_output=True, env=env)

    def configure(self, target="host"):
        result = self.cli("configure", "--target", target, "--out-dir", self.out)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(self.lock.is_file())

    def test_clean_host_restore_from_detached_lock(self):
        self.configure()
        detached = self.work / "seed.lock"
        shutil.copy2(self.lock, detached)
        shutil.rmtree(self.out)
        result = self.cli("restore", "--lock", detached, "--out-dir", self.out)
        self.assertEqual(result.returncode, 0, result.stderr)
        bundle = self.out / "current"
        subprocess.run([bundle / "host-demo"], check=True, capture_output=True)
        lock = json.loads(detached.read_bytes())
        self.assertEqual((bundle / "target.lock").read_bytes(), detached.read_bytes())
        self.assertEqual(lock["identity"]["board"], "linux-x86-64")
        for name in ("host-demo", "host.map"):
            self.assertEqual(hashlib.sha256((bundle / name).read_bytes()).hexdigest(), lock["artifacts"][name])

    def test_drift_preserves_current(self):
        self.configure()
        result = self.cli("restore", "--lock", self.lock, "--out-dir", self.out)
        self.assertEqual(result.returncode, 0, result.stderr)
        current = os.readlink(self.out / "current")
        lock = json.loads(self.lock.read_bytes())
        lock["tools"]["gcc"]["sha256"] = "0" * 64
        self.lock.write_text(json.dumps(lock))
        result = self.cli("restore", "--lock", self.lock, "--out-dir", self.out)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("tools", result.stderr)
        self.assertEqual(os.readlink(self.out / "current"), current)

    def test_incompatible_board_rejected(self):
        result = self.cli("configure", "--target", "avr", "--board", "nucleo-g474re",
                          "--out-dir", self.out)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("board", result.stderr)
        self.assertFalse(self.lock.exists())

    def test_failed_backend_keeps_last_complete_generation(self):
        ok = self.cli("build", "--target", "host", "--out-dir", self.out)
        self.assertEqual(ok.returncode, 0, ok.stderr)
        before = os.readlink(self.out / "current")
        bindir = self.work / "tools"
        bindir.mkdir()
        make = bindir / "make"
        make.write_text("#!/bin/sh\nif [ \"$1\" = '--version' ]; then echo test-make; exit 0; fi\nexit 17\n")
        make.chmod(0o755)
        env = {**os.environ, "PATH": str(bindir) + os.pathsep + os.environ["PATH"]}
        result = self.cli("build", "--target", "host", "--out-dir", self.out, env=env)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("build failed (17)", result.stderr)
        self.assertEqual(os.readlink(self.out / "current"), before)
        self.assertEqual(len(list((self.out / "generations").iterdir())), 1)

    def test_concurrent_publishers_reuse_complete_generation(self):
        args = ("build", "--target", "host", "--out-dir", self.out)
        with concurrent.futures.ThreadPoolExecutor(2) as executor:
            results = list(executor.map(lambda _: self.cli(*args), range(2)))
        for result in results:
            self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(len(list((self.out / "generations").iterdir())), 1)
        self.assertTrue((self.out / "current" / "build.log").is_file())

    def test_board_flash_dry_run_and_recorder(self):
        from engineering.history.locked_targets import identity
        from xplat import encoded
        for target, board, programmer, selector, binary, tool in [
                ("avr", "atmega328p-16mhz-ref", "atmelice_isp", "usb:TESTONLY", "link-echo.hex", "avrdude"),
                ("g474-freertos", "nucleo-g474re", "stlink", "ABCDEF001122", "app.elf", "openocd")]:
            with self.subTest(target=target):
                out = self.work / target
                data = b"unit-test-image"
                lock = encoded({"format": "xplat-target-lock-v1", "identity": identity(target),
                                "artifacts": {binary: hashlib.sha256(data).hexdigest()}})
                gen = out / "generations" / hashlib.sha256(lock).hexdigest()
                gen.mkdir(parents=True)
                (gen / binary).write_bytes(data)
                (gen / "target.lock").write_bytes(lock)
                (out / "current").symlink_to(gen)
                fake = out / tool
                fake.write_text("#!/bin/sh\nprintf '%s\\n' \"$@\" > \"$RECORD\"\n")
                fake.chmod(0o755)
                record = out / "argv"
                env = {**os.environ, "PATH": str(out), "RECORD": str(record)}
                args = ("flash", "--target", target, "--board", board, "--revision", "contract-v1",
                        "--programmer", programmer, "--device", selector, "--from-dir", out)
                plan = self.cli(*args, env=env)
                self.assertEqual(plan.returncode, 0, plan.stderr)
                self.assertFalse(record.exists())
                execute = self.cli(*args, "--execute", env=env)
                self.assertEqual(execute.returncode, 0, execute.stderr)
                self.assertEqual(record.read_text().splitlines(), json.loads(plan.stdout)["argv"][1:])
                record.unlink()
                (gen / binary).write_bytes(b"corruption")
                denied = self.cli(*args, "--execute", env=env)
                self.assertNotEqual(denied.returncode, 0)
                self.assertIn("image digest mismatch", denied.stderr)
                self.assertFalse(record.exists())

    def test_changed_source_in_another_checkout_is_rejected(self):
        from engineering.history.replay_targets import source_copy
        self.configure()
        clone = self.work / "other checkout"
        source_copy(clone, False)
        header = clone / "platform/sdk/include/xplat_link.h"
        header.write_bytes(header.read_bytes() + b"\n")
        result = subprocess.run([sys.executable, clone / "xplat.py", "restore",
                                 "--lock", self.lock, "--out-dir", self.out],
                                cwd=self.work, text=True, capture_output=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("lock mismatch: sources", result.stderr)
        self.assertFalse((self.out / "current").exists())
