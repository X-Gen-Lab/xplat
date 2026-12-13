"""The generated programming window follows the same verified partition map as the vector table."""
import json
from pathlib import Path
import unittest

from xplat_engine.resolver.cortex_layout import partition_layout, staging_header

ROOT = Path(__file__).resolve().parents[2]


class PartitionHeader(unittest.TestCase):
    def test_only_a_separate_and_aligned_staging_partition_can_be_exported(self):
        part = json.loads((ROOT / "platform/hardware/parts/stm32g474ret6.json").read_text())
        hardware = dict(memory=part["memory"], core={"capabilities": {}})
        origin = part["memory"]["flash"]["origin"]

        def export(role, **parts):
            layout = partition_layout({"partitions": parts}, role, hardware, "sram1")
            return staging_header(layout, origin)
        app = {"offset": 0, "size": 65536}
        staging = {"offset": 262144, "size": 4096}
        self.assertIsNone(export("app", app=app))
        self.assertIsNone(export("staging", app=app, staging=staging))
        for prefix in (512, 2048):
            protected = dict(staging, reserved_prefix=prefix)
            self.assertIsNone(export("app", app=app, staging=protected))
            self.assertIsNone(export("staging", app=app, staging=protected))
        header = export("app", app=dict(app, reserved_prefix=512), staging=staging)
        self.assertIn("XPLAT_ACTIVE_BASE 134218240u", header)
        self.assertIn("XPLAT_ACTIVE_BYTES 65024u", header)
        header = export("app", app=app, staging=staging)
        self.assertIn("XPLAT_STAGING_BASE 134479872u", header)
        self.assertIn("XPLAT_STAGING_BYTES 4096u", header)
        self.assertIn("XPLAT_ACTIVE_BASE 134217728u", header)
        self.assertIn("XPLAT_ACTIVE_BYTES 65536u", header)
        for offset in (0, 2048, 262145, 524288):
            with self.subTest(offset=offset), self.assertRaises(ValueError):
                export("app", app=app, staging=dict(staging, offset=offset))
