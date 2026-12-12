"""Exercise the read-only import boundary independently of optional upstream files."""
import tempfile
import unittest
import zipfile
from pathlib import Path

from engineering.quality.check_stm32_hardware import device_facts, difference, file_hash, pack_facts


class ImportTests(unittest.TestCase):
    def test_device_vectors_are_not_nvic_indices(self):
        header = '#include "core_cm0plus.h"\n#define __NVIC_PRIO_BITS 2U\nSysTick_IRQn=-1, USART1_IRQn=27,'
        normalized = device_facts(header)
        self.assertEqual(normalized["cpu"], "cortex-m0plus")
        self.assertEqual(normalized["irq.SYSTICK"], 15)
        self.assertEqual(normalized["irq.USART1"], 43)
        self.assertEqual(difference({"nvic_priority_bits": 4}, normalized),
                         [{"field": "nvic_priority_bits", "catalog": 4, "imported": 2}])
        with self.assertRaisesRegex(ValueError, "duplicate CMSIS"):
            device_facts(header + " USART1_IRQn = 3,")

    def test_pack_identity_alias_and_bank_order(self):
        with tempfile.TemporaryDirectory() as work:
            path = Path(work) / "fixture.pack"
            with zipfile.ZipFile(path, "w") as archive:
                archive.writestr("device.pdsc", """<package><family><debug svd="soc.svd"/>
                  <device Dname="Fixture">
                    <memory name="flash2" start="0x1040" size="64" default="1"/>
                    <memory name="flash1" start="0x1000" size="64" startup="1"/>
                    <memory name="flash3" start="0x2000" size="128" alias="flash1"/>
                  </device></family></package>""")
                archive.writestr("soc.svd", """<device><name>Fixture</name>
                  <interrupt><name>LINE</name><value>07</value></interrupt></device>""")
            pin = dict(device="Fixture", sha256=file_hash(path), url="local-fixture")
            soc = dict(id="fixture", interrupts={"irq.LINE": 23})
            self.assertEqual(pack_facts(path, pin, soc)["facts"],
                             {"irq.LINE": 23, "flash.origin": 0x1000, "flash.size": 128})
            with self.assertRaisesRegex(ValueError, "identity differs"):
                pack_facts(path, pin, dict(soc, id="other"))
            path.write_bytes(b"changed")
            with self.assertRaisesRegex(ValueError, "digest changed"):
                pack_facts(path, pin, soc)
