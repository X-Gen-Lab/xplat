"""Contract for the private offline component store (XP-015)."""
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
TOOL = ROOT / "engineering/scripts/registry.py"


def write_json(path, value):
    path.write_text(json.dumps(value), encoding="utf-8")


class RegistryTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.work = Path(temporary.name)
        self.store = self.work / "store"
        self.request = self.work / "request.json"
        self.lock = self.work / "components.lock"
        self.dest = self.work / "empty" / "vendor"
        self.request_for({"sample.value": "^1.0.0"})

    def command(self, action, *args):
        return [sys.executable, str(TOOL), action, "--registry", str(self.store),
                *map(str, args)]

    def call(self, action, *args, success=True):
        result = subprocess.run(self.command(action, *args), cwd=self.work,
                                capture_output=True, text=True)
        self.assertEqual(result.returncode == 0, success, result.stdout + result.stderr)
        return result.stderr

    def request_for(self, dependencies):
        write_json(self.request, {"schema": 1, "name": "reference.app",
                                  "dependencies": dependencies})

    def package(self, name, version, value=1, dependencies=None):
        root = self.work / (name + "-" + version)
        root.mkdir(exist_ok=True)
        (root / "value.h").write_text(f"#define SAMPLE_VALUE {value}\n")
        write_json(root / "component.json",
                   {"schema": 1, "id": name, "version": version,
                    "requires": {}, "exclusive_resources": []})
        write_json(root / "recipe.json",
                   {"schema": 1, "source": f"fixture:{name}@{version}",
                    "license": "LicenseRef-XPlat-Internal",
                    "dependencies": dependencies or {}, "manifest": "component.json",
                    "files": {"include/value.h": "value.h"}})
        return root / "recipe.json"

    def publish(self, *args, **kwargs):
        recipe = self.package(*args, **kwargs)
        self.call("publish", "--recipe", recipe)
        return recipe

    def lock_it(self, success=True):
        return self.call("lock", "--request", self.request, "--lock", self.lock,
                         success=success)

    def restore(self, success=True):
        return self.call("restore", "--lock", self.lock, "--dest", self.dest,
                         success=success)

    def test_two_releases_restore_and_compile_without_sources_or_live_index(self):
        old = self.publish("sample.value", "1.0.0", 11)
        self.lock_it()
        first_lock = self.lock.read_bytes()
        new = self.publish("sample.value", "1.1.0", 22)
        self.lock_it()
        second_lock = self.lock.read_bytes()
        shutil.rmtree(old.parent)
        shutil.rmtree(new.parent)
        (self.store / "index.json").unlink()
        for raw, expected in [(first_lock, 11), (second_lock, 22)]:
            self.lock.write_bytes(raw)
            self.restore()
            source = self.dest / "main.c"
            source.write_text('#include "value.h"\nint main(void) {return SAMPLE_VALUE;}\n')
            exe = self.dest / "demo"
            subprocess.run(["cc", "-std=c99", "-Werror", "-I", self.dest / "sample.value/include",
                            source, "-o", exe], check=True)
            self.assertEqual(subprocess.run([exe]).returncode, expected)
            shutil.rmtree(self.dest)

    def test_missing_and_conflicting_dependencies_report_both_requesters(self):
        self.request_for({"sample.a": "1.0.0", "sample.b": "1.0.0"})
        self.publish("sample.a", "1.0.0", dependencies={"absent.pkg": "1.0.0"})
        self.publish("sample.b", "1.0.0", dependencies={"absent.pkg": "2.0.0"})
        message = self.lock_it(False)
        self.assertIn("absent.pkg", message)
        self.assertIn("sample.a", message)
        self.assertFalse(self.lock.exists())
        self.publish("absent.pkg", "1.0.0")
        self.publish("absent.pkg", "2.0.0")
        message = self.lock_it(False)
        self.assertIn("fixture:sample.a@1.0.0", message)
        self.assertIn("fixture:sample.b@1.0.0", message)
        self.assertIn("reference.app", message)

    def test_backtracks_if_preferred_release_has_missing_dependency(self):
        self.publish("sample.value", "1.0.0")
        self.publish("sample.value", "1.9.0", dependencies={"absent.pkg": "1.0.0"})
        self.lock_it()
        lock = json.loads(self.lock.read_bytes())
        self.assertEqual(lock["packages"]["sample.value"]["version"], "1.0.0")

    def test_cycle_and_zero_major_caret_rejected(self):
        self.publish("sample.value", "0.2.4", dependencies={"sample.value": "^0.2.0"})
        self.request_for({"sample.value": "^0.2.0"})
        self.assertIn("cycle", self.lock_it(False))
        self.request_for({"sample.value": "^0.1.9"})
        self.assertIn("sample.value", self.lock_it(False))

    def test_corrupt_or_missing_blob_preserves_output_and_lock(self):
        recipe = self.publish("sample.value", "1.0.0")
        self.lock_it()
        existing = self.lock.read_bytes()
        digest = hashlib.sha256((recipe.parent / "value.h").read_bytes()).hexdigest()
        blob = self.store / "objects" / digest
        blob.write_bytes(b"wrong")
        for _ in range(2):
            message = self.restore(False)
            self.assertIn("fixture:sample.value@1.0.0", message)
            self.assertIn("reference.app", message)
            self.assertIn(digest, message)
            self.assertFalse(self.dest.exists())
            self.assertEqual(existing, self.lock.read_bytes())
            blob.unlink(missing_ok=True)

    def test_publication_is_immutable_and_concurrent(self):
        args = [self.package("sample.value", "1.0.0"),
                self.package("sample.other", "1.0.0")]
        procs = [subprocess.Popen(self.command("publish", "--recipe", r),
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE)
                 for r in args * 3]
        for proc in procs:
            out, err = proc.communicate()
            self.assertEqual(proc.returncode, 0, (out, err))
        index = self.store / "index.json"
        initial = index.read_bytes()
        self.assertEqual(set(json.loads(initial)["packages"]), {"sample.value", "sample.other"})
        (args[0].parent / "value.h").write_text("#define REPLACED 1\n")
        self.assertIn("immutable", self.call("publish", "--recipe", args[0], success=False))
        self.assertEqual(index.read_bytes(), initial)

    def test_source_escape_symlink_and_package_name_escape_rejected(self):
        recipe = self.package("sample.value", "1.0.0")
        (recipe.parent / "linked").symlink_to(self.request)
        original = json.loads(recipe.read_bytes())
        for files in ({"x": "../request.json"}, {"../spill": "value.h"},
                      {"directory": "value.h", "directory/member": "value.h"},
                      {"component.json": "value.h"}, {"x": "linked"}):
            with self.subTest(files=files):
                write_json(recipe, dict(original, files=files))
                self.call("publish", "--recipe", recipe, success=False)
                self.assertFalse((self.store / "index.json").exists())

    def test_lock_tamper_and_restore_to_nonempty_are_atomic(self):
        self.publish("sample.value", "1.0.0")
        self.lock_it()
        lock = json.loads(self.lock.read_bytes())
        self.dest.mkdir(parents=True)
        sentinel = self.dest / "keep"
        sentinel.write_text("untouched")
        self.restore(False)
        self.assertEqual(sentinel.read_text(), "untouched")
        sentinel.unlink()
        lock["packages"]["sample.value"]["source"] = "invented"
        write_json(self.lock, lock)
        self.restore(False)
        self.assertEqual(list(self.dest.iterdir()), [])

    def test_lock_cannot_overwrite_authoritative_inputs(self):
        self.publish("sample.value", "1.0.0")
        for destination in (self.request, self.store / "index.json"):
            before = destination.read_bytes()
            self.call("lock", "--request", self.request, "--lock", destination,
                      success=False)
            self.assertEqual(destination.read_bytes(), before)

    def test_tampered_snapshot_refused_before_destination_creation(self):
        self.publish("sample.value", "1.0.0")
        self.lock_it()
        snapshot = json.loads(self.lock.read_bytes())["snapshot_sha256"]
        (self.store / "snapshots" / (snapshot + ".json")).write_text("{}")
        error = self.restore(False)
        self.assertIn(snapshot, error)
        self.assertIn("reference.app", error)
        self.assertFalse(self.dest.exists())
