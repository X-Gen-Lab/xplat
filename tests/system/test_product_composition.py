"""An external product consumes frozen target builds and verifies the published package."""
import hashlib
import json
import shutil
import signal
import subprocess
import sys
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch
import zipfile

from xplat_engine import product
from xplat_engine.product import action, load_product

ROOT = Path(__file__).resolve().parents[2]


class ProductCompositionTests(unittest.TestCase):
    def setUp(self):
        self.work = tempfile.TemporaryDirectory()
        self.addCleanup(self.work.cleanup)
        self.root = Path(self.work.name)
        self.product = self.root / "product.json"
        self.out = self.root / "out"
        self.spec = {"schema": 1, "kind": "product", "id": "robot-test", "version": "1.0.0",
                     "images": [dict(id=k, node=k, image="app", board="linux-x86-64", revision="contract-v1",
                                     target="host", profile="host", project="@xplat/examples/composition/project.json",
                                     depends_on=[] if k == "sensor" else ["sensor"]) for k in ("console", "sensor")]}

    def write(self):
        self.product.write_text(json.dumps(self.spec))
        return self.product

    def act(self, command, **options):
        return action(command, self.product, ROOT, self.out, **options)

    def test_plan_detects_cycle_duplicate_identity_and_path_escape(self):
        self.write()
        self.assertEqual([i["id"] for i in load_product(self.product, ROOT)[1]], ["sensor", "console"])
        for field, value, diagnostic in (("depends_on", ["console"], "cycle"), ("node", "console", "duplicate"),
                                         ("project", "../../unknown.json", "escapes")):
            item = self.spec["images"][1]
            original = item[field]
            item[field] = value
            with self.assertRaisesRegex(ValueError, diagnostic):
                load_product(self.write(), ROOT)
            item[field] = original

    def test_external_product_round_trip_and_atomic_failure(self):
        self.write()
        self.act("configure")
        self.act("build", locked=True)
        self.act("test", locked=True)
        with patch("xplat_engine.backends.gnu.build", side_effect=AssertionError("product rebuilt its image")):
            archive = self.act("package", locked=True)
        self.act("verify", archive=archive)
        with zipfile.ZipFile(archive) as verified:
            proof = json.loads(verified.read("inventory.json"))["verification"]
            self.assertEqual({k: v["level"] for k, v in proof.items()}, {"console": "host", "sensor": "host"})
        before = archive.read_bytes()
        proof_file = self.out / product.PRODUCT_PROOF
        previous_proof = proof_file.read_bytes()
        failed = {"level": "host", "exit_code": 23, "passed": False}
        with patch("xplat_engine.verification.executors.host.execute", return_value=failed):
            with self.assertRaisesRegex(ValueError, "executor"):
                self.act("test", locked=True)
        with self.assertRaisesRegex(ValueError, "successful current test"):
            self.act("package", locked=True)
        proof_file.write_bytes(previous_proof)
        with self.assertRaisesRegex(ValueError, "successful current test"):
            self.act("package", locked=True)
        self.assertEqual(archive.read_bytes(), before)
        self.act("test", locked=True)
        detached = self.root / "no-build"
        with patch.object(product, "validate_report", wraps=product.validate_report) as reports:
            action("verify", self.product, ROOT, detached, archive=archive,
                   expected_sha256=hashlib.sha256(before).hexdigest())
        self.assertEqual(len(reports.call_args_list), len(self.spec["images"]))
        for _, options in reports.call_args_list:
            self.assertTrue(options["require_status"])
            self.assertEqual(options["plan"]["format"], "xplat-build-ir-v2")
            self.assertFalse(options.get("historical", False))
        with zipfile.ZipFile(archive) as built:
            embedded = self.root / "offline-product.json"
            embedded.write_bytes(built.read("product.json"))
        action("verify", embedded, ROOT, detached, archive=archive, expected_sha256=hashlib.sha256(before).hexdigest())
        self.assertFalse(detached.exists())
        with self.assertRaisesRegex(ValueError, "digest"):
            action("verify", self.product, ROOT, detached, archive=archive, expected_sha256="0"*64)
        self.assertEqual(before, self.act("package", locked=True).read_bytes())
        snapshot = self.root / "received.zip"
        snapshot.write_bytes(before)
        original_read = Path.read_bytes

        def read_then_replace(path):
            data = original_read(path)
            if path == snapshot:
                path.write_bytes(b"truncated transfer")
            return data

        with patch.object(Path, "read_bytes", read_then_replace):
            action("verify", embedded, ROOT, detached, archive=snapshot, expected_sha256=hashlib.sha256(before).hexdigest())
        self.assertEqual(snapshot.read_bytes(), b"truncated transfer")
        damaged = self.root / "damaged.zip"
        with zipfile.ZipFile(archive) as src, zipfile.ZipFile(damaged, "w") as dest:
            for name in src.namelist():
                data = src.read(name)
                dest.writestr(name, data+b"!" if name.endswith("app.elf") else data)
        with self.assertRaisesRegex(ValueError, "digest|inventory"):
            self.act("verify", archive=damaged)
        rewritten = self.root / "rewritten.zip"
        rewritten.write_bytes(before)
        with zipfile.ZipFile(rewritten, "a") as bundle:
            bundle.comment = b"repacked for transfer"
        with self.assertRaisesRegex(ValueError, "archive digest mismatch"):
            self.act("verify", archive=rewritten)
        self.spec["images"][0]["board"] = "wrong-board"
        self.write()
        with self.assertRaisesRegex(ValueError, "lock"):
            self.act("package", locked=True)
        with self.assertRaisesRegex(ValueError, "board"):
            self.act("configure")
        self.assertEqual(before, archive.read_bytes())

    def test_detached_verification_rejects_incomplete_producer_output_even_with_matching_hashes(self):
        from xplat_engine.model.build import GENERATED_METADATA

        self.spec["images"] = self.spec["images"][1:]
        self.write()
        self.act("test")
        archive = self.act("package", locked=True)
        with zipfile.ZipFile(archive) as bundle:
            original = {name: bundle.read(name) for name in bundle.namelist()}

        def digest(data):
            return hashlib.sha256(data).hexdigest()

        prefix = "images/sensor/"
        for case, error in (("payload", "no payload"), ("resources", "incomplete"),
                            ("manifest", "unrecognized"), ("composition", "IR digest"),
                            ("measurement", "expected an object"), ("budget", "exceeds budget")):
            with self.subTest(case=case):
                members = original.copy()
                inventory = json.loads(members["inventory.json"])
                manifest = json.loads(members[prefix + "manifest.json"])
                if case == "payload":
                    for name in manifest["files"].keys() - GENERATED_METADATA:
                        del members[prefix + name]
                elif case == "resources":
                    del members[prefix + "resources.json"]
                elif case == "manifest":
                    manifest["format"] = "unrecognized"
                elif case == "composition":
                    members[prefix + "composition.json"] = b"{}"
                elif case == "measurement":
                    members[prefix + "resources.json"] = b"[]"
                else:
                    plan = json.loads(members[prefix + "build-ir.json"])
                    plan["budget"] = {"flash_bytes": 1}
                    ir = product.canonical_json(plan)
                    members[prefix + "build-ir.json"] = members[prefix + "composition.json"] = ir
                    lock = json.loads(members[prefix + "platform.lock"])
                    lock["plan_sha256"] = digest(ir)
                    members[prefix + "platform.lock"] = product.canonical_json(lock)
                    members[prefix + "resources.json"] = b'{"flash_bytes":2}'
                    top = json.loads(members["product.lock"])
                    top["images"][0].update(ir_sha256=digest(ir), lock_sha256=digest(members[prefix + "platform.lock"]))
                    members["product.lock"] = product.canonical_json(top)
                    inventory["lock_sha256"] = digest(members["product.lock"])
                manifest["files"] = {k: digest(members[prefix + k]) for k in manifest["files"] if prefix + k in members}
                members[prefix + "manifest.json"] = product.canonical_json(manifest)
                files = {**manifest["files"], "manifest.json": digest(members[prefix + "manifest.json"])}
                inventory["images"]["sensor"] = files
                inventory["verification"]["sensor"]["inputs"] = product._image_identity(files)
                members["inventory.json"] = product.canonical_json(inventory)
                sample = self.root / f"{case}.zip"
                with zipfile.ZipFile(sample, "w") as revised:
                    for name, data in members.items():
                        revised.writestr(name, data)
                with self.assertRaisesRegex(ValueError, error):
                    self.act("verify", archive=sample, expected_sha256=digest(sample.read_bytes()))

    def test_packaging_requires_latest_success_and_keeps_previous_release_verifiable(self):
        project = self.root / "consumer"
        shutil.copytree(ROOT / "examples/composition", project)
        console = self.root / "console"
        shutil.copytree(project, console)
        for row in self.spec["images"]:
            row["project"] = ("console" if row["id"] == "console" else "consumer") + "/project.json"
        self.write()
        flag = self.root / "fail"
        source = console / "app/main.c"
        source.write_text('#include <stdio.h>\nint main(void) { return fopen("' + flag.as_posix() +
                          '", "r") ? 23 : 0; }\n')
        self.act("configure")
        with self.assertRaisesRegex(ValueError, "successful.*test"):
            self.act("package", locked=True)
        self.act("test", locked=True)
        archive = self.act("package", locked=True)
        old = archive.read_bytes()
        flag.touch()
        with self.assertRaises(subprocess.CalledProcessError) as failed:
            self.act("test", locked=True)
        self.assertEqual(failed.exception.returncode, 23)
        with self.assertRaisesRegex(ValueError, "successful.*test"):
            self.act("package", locked=True)
        self.assertEqual(archive.read_bytes(), old)
        self.act("verify", archive=archive)
        source.write_text('int main(void) { return 7; }\n')
        self.act("configure")
        with self.assertRaises((ValueError, subprocess.CalledProcessError)):
            self.act("test", locked=True)
        with self.assertRaisesRegex(ValueError, "successful.*test"):
            self.act("package", locked=True)
        self.assertEqual(archive.read_bytes(), old)
        self.act("verify", archive=archive)
        for options in (["--out-dir", str(self.out)], ["--sha256", hashlib.sha256(old).hexdigest()]):
            cli = subprocess.run([sys.executable, "-m", "xplat_engine", "verify", "--product", str(self.product),
                                  "--archive", str(archive), *options], cwd=ROOT, capture_output=True, text=True)
            self.assertEqual(cli.returncode, 0, cli.stderr)

    def test_all_frozen_inputs_are_rechecked_before_publishing_product_state(self):
        sensor = self.root / "sensor"
        shutil.copytree(ROOT / "examples/composition", sensor)
        self.spec["images"][1]["project"] = "sensor/project.json"
        self.spec["notices"] = {"notice.txt": "notice.txt"}
        notice = self.root / "notice.txt"
        notice.write_text("Product notice\n")
        self.write()
        self.act("test")
        archive = self.act("package", locked=True)
        original = archive.read_bytes()
        lock = self.out / "product.lock"
        saved_lock = lock.read_bytes()
        source = sensor / "app/main.c"
        run_member = product._run

        def change_during(command, file, error):
            saved = file.read_bytes()

            def run_then_edit(row, *args, **kwargs):
                result = run_member(row, *args, **kwargs)
                if row["id"] == "console":
                    file.write_bytes(saved + b"\n")
                return result

            try:
                with patch.object(product, "_run", run_then_edit), self.assertRaisesRegex(ValueError, error):
                    self.act(command, locked=command != "configure")
                self.assertEqual(lock.read_bytes(), saved_lock)
                self.assertEqual(archive.read_bytes(), original)
                if command == "test":
                    self.assertFalse((self.out / product.PRODUCT_PROOF).exists())
                    with self.assertRaisesRegex(ValueError, "lock input digest changed"):
                        self.act("configure", locked=True)
            finally:
                file.write_bytes(saved)

        self.spec["version"] = "1.0.1"
        self.write()
        change_during("configure", self.product, "descriptor changed")
        self.spec["version"] = "1.0.0"
        self.write()
        change_during("package", notice, "notice changed")
        change_during("test", source, "lock input digest changed")
        with self.assertRaisesRegex(ValueError, "no successful current test"):
            self.act("package", locked=True)
        self.act("configure", locked=True)
        self.act("test", locked=True)
        self.assertEqual(self.act("package", locked=True).read_bytes(), original)

    def test_member_attempt_must_belong_to_the_complete_product_test(self):
        self.write()
        self.act("test")
        archive = self.act("package", locked=True)
        original = archive.read_bytes()
        store = self.out / "configurations" / hashlib.sha256((self.out / "product.lock").read_bytes()).hexdigest()
        cli = [sys.executable, ROOT / "xplat.py", "test", "--locked", "--out-dir", store / "sensor",
               "--project", ROOT / "examples/composition/project.json"]
        subprocess.run(cli, check=True, capture_output=True)
        with self.assertRaisesRegex(ValueError, "generations or attempts differ"):
            self.act("package", locked=True)
        run_member = product._run

        def run_then_replace(row, path, root, directory, command, **kwargs):
            attempt = run_member(row, path, root, directory, command, **kwargs)
            if row["id"] == "sensor":
                subprocess.run(cli, check=True, capture_output=True)
            return attempt

        with patch.object(product, "_run", side_effect=run_then_replace):
            with self.assertRaisesRegex(ValueError, "superseded during the product test"):
                self.act("test", locked=True)
        with self.assertRaisesRegex(ValueError, "successful current test"):
            self.act("package", locked=True)
        self.assertEqual(archive.read_bytes(), original)
        self.act("verify", archive=archive)
        self.act("test", locked=True)
        self.assertEqual(self.act("package", locked=True).read_bytes(), original)

    def test_locked_notice_travels_with_the_product_and_verifies_offline(self):
        self.spec["images"] = self.spec["images"][1:]
        self.spec["notices"] = {"component.txt": "notice.txt"}
        self.write()
        notice = self.root / "notice.txt"
        notice.write_bytes(b"Component notice\n")
        self.act("configure")
        self.act("test", locked=True)
        archive = self.act("package", locked=True)
        trusted = hashlib.sha256(archive.read_bytes()).hexdigest()
        with zipfile.ZipFile(archive) as bundle:
            self.assertEqual(bundle.read("notices/component.txt"), notice.read_bytes())
            lock = json.loads(bundle.read("product.lock"))
            self.assertEqual(lock["notices"], {"component.txt": hashlib.sha256(notice.read_bytes()).hexdigest()})
        notice.write_bytes(b"Updated component notice\n")
        with self.assertRaisesRegex(ValueError, "notice changed"):
            self.act("package", locked=True)
        with self.assertRaisesRegex(ValueError, "notice changed"):
            self.act("test", locked=True)
        notice.write_bytes(b"Component notice\n")
        with self.assertRaisesRegex(ValueError, "successful current test"):
            self.act("package", locked=True)
        self.act("test", locked=True)
        self.assertEqual(self.act("package", locked=True).read_bytes(), archive.read_bytes())
        self.assertEqual(hashlib.sha256(archive.read_bytes()).hexdigest(), trusted)
        notice.unlink()
        self.act("verify", archive=archive, expected_sha256=trusted)
        with self.assertRaisesRegex(ValueError, "missing project"):
            self.act("configure")

    def test_concurrent_packaging_after_interrupted_product_test(self):
        project = self.root / "sensor"
        shutil.copytree(ROOT / "examples/composition", project)
        self.spec["images"] = [row for row in self.spec["images"] if row["id"] == "sensor"]
        self.spec["images"][0]["project"] = "sensor/project.json"
        self.write()
        stall, ready = self.root / "stall", self.root / "ready"
        (project / "app/main.c").write_text(
            "#define _POSIX_C_SOURCE 200809L\n#include <stdio.h>\n#include <time.h>\n#include <unistd.h>\n"
            f'int main(void) {{ if (access("{stall}", F_OK)) return 0;\n'
            f' FILE *marker = fopen("{ready}", "w"); if (!marker) return 2; fclose(marker);\n'
            " struct timespec delay = {1, 0}; for (;;) nanosleep(&delay, 0); }\n")
        self.act("configure")
        self.act("test", locked=True)
        archive = self.act("package", locked=True)
        old = archive.read_bytes()
        stall.touch()
        cli = [sys.executable, ROOT / "xplat.py"]
        args = ["--product", self.product, "--out-dir", self.out, "--locked"]
        with subprocess.Popen([*cli, "test", *args], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) as test:
            try:
                deadline = time.monotonic() + 8
                while not ready.is_file() and test.poll() is None and time.monotonic() < deadline:
                    time.sleep(0.02)
                self.assertTrue(ready.is_file())
                with subprocess.Popen([*cli, "package", *args], stdout=subprocess.PIPE, stderr=subprocess.PIPE) as pack:
                    try:
                        with self.assertRaises(subprocess.TimeoutExpired):
                            pack.wait(timeout=0.2)
                        test.send_signal(signal.SIGINT)
                        self.assertNotEqual(test.wait(timeout=5), 0)
                        _, error = pack.communicate(timeout=5)
                        self.assertNotEqual(pack.returncode, 0)
                        self.assertIn(b"successful current test", error)
                    finally:
                        if pack.poll() is None:
                            pack.kill()
            finally:
                if test.poll() is None:
                    test.send_signal(signal.SIGINT)
        self.assertEqual(archive.read_bytes(), old)
        self.act("verify", archive=archive)

    def test_default_product_output_revokes_proof_before_member_validation(self):
        project = self.root / "external"
        shutil.copytree(ROOT / "examples/composition", project)
        for row in self.spec["images"]:
            row["project"] = "external/project.json"
        self.out = None
        self.write()
        self.act("test")
        archive = self.act("package", locked=True)
        old = archive.read_bytes()
        manifest = project / "project.json"
        before = manifest.read_bytes()
        manifest.unlink()
        with self.assertRaisesRegex(ValueError, "missing project"):
            self.act("test", locked=True)
        manifest.write_bytes(before)
        with self.assertRaisesRegex(ValueError, "successful current test"):
            self.act("package", locked=True)
        self.assertEqual(archive.read_bytes(), old)
