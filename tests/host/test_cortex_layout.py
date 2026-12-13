"""Partition boundaries, bank reachability and ownership are decided before starting the compiler."""
import json
from pathlib import Path
import tempfile
import unittest

from xplat_engine.resolver import resolve
from xplat_engine.resolver.cortex_layout import partition_layout


ROOT = Path(__file__).resolve().parents[2]


class LayoutTests(unittest.TestCase):
    def setUp(self):
        def read(path):
            return json.loads((ROOT / "platform/hardware" / path).read_text())
        self.hw = dict(memory=read("parts/stm32h743zit6.json")["memory"], core=read("cores/cortex-m7.json"))

    def layout(self, **spec):
        return partition_layout(spec, "app", self.hw, "axi")

    def test_payload_reserves_header_without_splitting_a_sector(self):
        part = {"offset": 0x20000, "size": 0x20000}
        for bad in (-1, 256, 65537, 0x20000, True):
            with self.subTest(prefix=bad), self.assertRaises(ValueError):
                self.layout(partitions={"app": dict(part, reserved_prefix=bad)})
        selected = self.layout(partitions={"app": dict(part, reserved_prefix=1024)})
        self.assertEqual((selected["origin"], selected["size"]), (0x08020400, 0x20000 - 1024))

    def test_split_and_two_banks(self):
        layout = self.layout(partitions={"app": {"offset": 0x20000, "size": 0xe0000},
                                         "boot": {"offset": 0, "size": 0x20000}},
                             dma_bank="sram1", dma_controller="dma1", stack=4096)
        self.assertEqual((layout["origin"], layout["alignment"], layout["ram"]), (0x08020000, 32, "axi"))

    def test_overflow_overlap_alignment_and_roles(self):
        for invalid in ({"offset": 0, "size": 1}, {"offset": 1, "size": 0x20000},
                        {"offset": True, "size": 0x20000}, {"offset": 0, "size": 0x210000}):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                self.layout(partitions={"app": invalid})
        with self.assertRaisesRegex(ValueError, "overlapping"):
            self.layout(partitions={"app": {"offset": 0, "size": 0x40000},
                                    "staging": {"offset": 0x20000, "size": 0x20000}})
        with self.assertRaisesRegex(ValueError, "missing partition"):
            self.layout(partitions={"boot": {"offset": 0, "size": 0x20000}})

    def test_dma_and_stack(self):
        with self.assertRaisesRegex(ValueError, "cannot access"):
            self.layout(dma_bank="dtcm", dma_controller="dma1")
        for invalid in ({"stack": 0x80000}, {"heap": 9}, {"dma_bank": "flash"}, {"clock": 200}):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                self.layout(**invalid)

    def test_layout_must_have_a_real_owner(self):
        with tempfile.TemporaryDirectory() as work:
            path = Path(work) / "project.json"
            app = json.loads((ROOT / "examples/getting-started/project.json").read_bytes())
            app.update(layout={"stack": 1024}, manifests=["app.json"], application="example", providers={})
            path.write_text(json.dumps(app))
            (path.parent / "app.json").write_text(json.dumps(dict(
                schema=2, kind="component", id="example", version="1.0.0", sources=[], headers=[],
                dependencies=[], provides={}, requires={}, uses=[])))
            with self.assertRaisesRegex(ValueError, "layout requires"):
                resolve(path, ROOT)
