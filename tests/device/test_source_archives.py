"""Check the immutable, allow-listed source package used by the FreeRTOS target."""
import copy
import hashlib
import io
from pathlib import Path
import tarfile
import tempfile
import unittest

from xplat_engine.model.archive_inputs import archive_files, resolve_archives, stage_archives
from xplat_engine.model.manifest import Inputs


class SourceArchiveTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.platform = self.root / "sdk"
        self.platform.mkdir()
        self.stage = self.root / "stage"
        self.input = Inputs(self.root, self.platform)
        self.entry = dict(id="port", file="@xplat/kernel.tgz", prefix="upstream", sources=["task.c"],
                          headers=["include/task.h"])
        self.create([("upstream/task.c", b"int task;"), ("upstream/include/task.h", b"extern int task;")])

    def create(self, members):
        archive = self.platform / "kernel.tgz"
        with tarfile.open(archive, "w:gz") as out:
            for name, data in members:
                item = tarfile.TarInfo(name)
                if data is None:
                    item.type = tarfile.SYMTYPE
                    item.linkname = "elsewhere"
                    out.addfile(item)
                else:
                    item.size = len(data)
                    out.addfile(item, io.BytesIO(data))
        self.entry["sha256"] = hashlib.sha256(archive.read_bytes()).hexdigest()

    def resolve(self):
        return resolve_archives([self.entry], "project", self.root, self.input)

    def stage_inputs(self, plan):
        for key in archive_files(plan):
            dest = self.stage / key
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(self.input.paths[key].read_bytes())

    def test_frozen_members_are_the_only_extracted_files(self):
        self.create([("upstream/task.c", b"int task;"), ("upstream/include/task.h", b"int task;"),
                     ("upstream/extra.c", b"unselected()")])
        plan = self.resolve()
        self.assertEqual(plan["sources"], ["archive/port/task.c"])
        self.assertEqual(plan["headers"], ["archive/port/include/task.h"])
        self.stage_inputs(plan)
        stage_archives(plan, self.stage)
        self.assertEqual((self.stage / plan["sources"][0]).read_bytes(), b"int task;")
        self.assertFalse((self.stage / "archive/port/extra.c").exists())

    def test_inconsistent_inputs_stop_before_staging(self):
        for field, value in [("sha256", "0"*64), ("sources", ["missing.c"]), ("sources", ["../task.c"]),
                             ("sources", ["task.c", "task.c"]), ("headers", ["task.c"]),
                             ("prefix", "/system"), ("id", "../outside"), ("file", [])]:
            old = self.entry[field]
            with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                self.entry[field] = value
                self.resolve()
            self.entry[field] = old
        with self.assertRaisesRegex(ValueError, "duplicate"):
            resolve_archives([self.entry, self.entry], "project", self.root, self.input)

    def test_nonregular_and_duplicate_members_rejected(self):
        for members in [[("upstream/task.c", None)], [("upstream/task.c", b"1"), ("upstream/task.c", b"2")],
                        [("upstream/../extra", b"unsafe")]]:
            with self.subTest(members=members), self.assertRaises(ValueError):
                self.create(members)
                self.resolve()

    def test_digest_changes_do_not_enter_compiler_input(self):
        plan = self.resolve()
        self.stage_inputs(plan)
        altered = copy.deepcopy(plan)
        altered["archives"][0]["members"]["task.c"] = "0"*64
        with self.assertRaisesRegex(ValueError, "member digest mismatch"):
            stage_archives(altered, self.stage)
        (self.stage / "platform/kernel.tgz").write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "staged archive digest mismatch"):
            stage_archives(plan, self.stage)
