"""Exercise the two actual packaged Linux programs over the local TCP/IP stack."""
from contextlib import contextmanager
import hashlib
import json
from pathlib import Path
import select
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import zipfile

ROOT = Path(__file__).resolve().parents[2]
PRODUCT = ROOT / "products/esp-robot-gateway"


class GatewaySystem(unittest.TestCase):
    def run_cli(self, step, *args, success=True):
        command = [sys.executable, ROOT / "xplat.py", step, "--product", self.project / "host-system.json",
                   "--out-dir", self.out, *args]
        result = subprocess.run(command, text=True, capture_output=True, timeout=180, cwd=self.work)
        self.assertEqual(result.returncode == 0, success, result.stdout + result.stderr)
        return result.stdout + result.stderr

    @contextmanager
    def serve(self):
        with subprocess.Popen([self.gateway, "serve", self.config], stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, text=True) as process:
            try:
                self.assertTrue(select.select([process.stdout], [], [], 5)[0], "no gateway startup")
                ready = process.stdout.readline()
                self.assertRegex(ready, r"^Gateway ready port=[0-9]+\n$")
                self.address = ("127.0.0.1", int(ready.split("=")[1]))
                yield
            finally:
                process.terminate()
                try:
                    _, log = process.communicate(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
                    raise
                self.assertEqual(process.returncode, 0, log)

    def wait_status(self, *, min_failures=0, **fields):
        deadline = time.monotonic() + 5
        while True:
            self.udp.sendto(b"STATUS", self.address)
            data, address = self.udp.recvfrom(512)
            self.assertEqual(address, self.address)
            state = json.loads(data)
            if fields.items() <= state.items() and state["failures"] >= min_failures:
                return state
            if time.monotonic() >= deadline:
                self.fail(f"{fields} missing from {state}")
            time.sleep(.02)

    def submit(self, node, boot, sequence, value, flags=0):
        subprocess.run([self.peer, str(self.address[1]), *map(str, (node, boot, sequence, value, flags))],
                       check=True, timeout=3)

    def test_host_product_network_recovery_and_failed_member(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.work = Path(tmp)
            self.project = self.work / "robot"
            shutil.copytree(PRODUCT, self.project)
            self.out = self.work / "out"
            self.run_cli("test")
            self.run_cli("package", "--locked")
            archive = self.out / "robot-host-system-0.6.0.zip"
            self.run_cli("verify", "--archive", archive)
            before = archive.read_bytes()
            self.gateway, self.peer = self.work / "gateway", self.work / "peer"
            with zipfile.ZipFile(archive) as bundle:
                for binary in (self.gateway, self.peer):
                    name = "images/" + binary.name
                    binary.write_bytes(bundle.read(name + "/app.elf"))
                    binary.chmod(0o700)
                    ir = json.loads(bundle.read(name + "/build-ir.json"))
                    self.assertEqual(ir["inputs"]["project/gateway/gateway.c"],
                                     hashlib.sha256((PRODUCT / "gateway/gateway.c").read_bytes()).hexdigest())
                    self.assertIn("robot_receive", subprocess.check_output(["nm", binary], text=True))
            self.config = self.work / "config.bin"
            self.udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            self.addCleanup(self.udp.close)
            self.udp.settimeout(1)
            with socket.socket() as collector:
                collector.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                collector.bind(("127.0.0.1", 0))
                collector.settimeout(3)
                # The bound collector refuses the first connect until listen.
                cmd = [self.gateway, "config", self.config, str(collector.getsockname()[1])]
                subprocess.run(cmd + ["500"], check=True)
                saved = self.config.read_bytes()
                self.assertEqual(subprocess.run(cmd + ["0"]).returncode, 2)
                self.assertEqual(self.config.read_bytes(), saved)
                with self.serve():
                    self.wait_status(collector=0, min_failures=1)
                    self.submit(2, 2, 1, 90)
                    self.wait_status(collector=0, pending=2)
                    self.wait_status(online=0, expired=1, pending=0)
                    collector.listen()
                    with collector.accept()[0] as resumed:
                        resumed.settimeout(3)
                        self.submit(2, 2, 2, 91)
                        with resumed.makefile("rb") as lines:
                            self.assertEqual(json.loads(lines.readline())["sequence"], 2)
                # Rebind the same port without listening to force a fresh dial failure.
                collector.close()
                collector = socket.socket()
                self.addCleanup(collector.close)
                collector.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                collector.bind(("127.0.0.1", int(cmd[-1])))
                collector.settimeout(3)
                with self.serve():
                    self.wait_status(collector=0, timeout_ms=500, min_failures=1)
                    self.submit(1, 7, 1, 130)
                    self.submit(1, 7, 2, 126)
                    self.wait_status(pending=1, coalesced=1)
                    collector.listen()
                    with collector.accept()[0] as upstream:
                        upstream.settimeout(3)
                        with upstream.makefile("rb") as lines:
                            self.assertEqual(json.loads(lines.readline()),
                                             dict(node=1, boot=7, sequence=2, value=126, flags=0))
                            self.submit(2, 15, 78, 0x7e7d, 3)
                            self.submit(3, 2, 0, 90)
                            self.assertEqual(json.loads(lines.readline()),
                                             dict(node=2, boot=15, sequence=78, value=0x7e7d, flags=3))
                            self.assertEqual(json.loads(lines.readline())["node"], 3)
                            self.wait_status(accepted=4, collector=1, faults=2, update_failures=1)
                            self.udp.sendto(bytes.fromhex("7e0361626382cb7e"), self.address)
                            self.wait_status(invalid=1, accepted=4)
                    self.wait_status(online=0, expired=3, connects=2)
                    with collector.accept()[0] as resumed:
                        resumed.settimeout(3)
                        self.submit(2, 16, 0, 0)
                        self.wait_status(online=2, restarts=1, accepted=5)
                        with resumed.makefile("rb") as lines:
                            self.assertEqual(json.loads(lines.readline())["boot"], 16)
                with self.serve():
                    self.wait_status(accepted=0, online=0, timeout_ms=500)
                self.config.write_bytes(saved[:-1])
                refused = subprocess.run([self.gateway, "serve", self.config], timeout=3, capture_output=True)
                self.assertEqual(refused.returncode, 2)
                self.assertIn(b"configuration rejected", refused.stderr)
            # Rebuild the actual peer to return a failing exit code on self-test.
            peer = self.project / "peer/main.c"
            original = peer.read_text()
            self.assertIn("return !robot_self_check();", original)
            peer.write_text(original.replace("return !robot_self_check();", "return 23;"))
            self.run_cli("configure")
            self.assertIn("23", self.run_cli("test", "--locked", success=False))
            self.assertIn("successful current test", self.run_cli("package", "--locked", success=False))
            self.assertEqual(archive.read_bytes(), before)
            self.run_cli("verify", "--archive", archive)
