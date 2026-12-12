"""Exercise new hardware packages at the same public resolution boundary as a project."""
from pathlib import Path
import unittest

from xplat_engine.model.hardware import erase_boundaries
from xplat_engine.model.manifest import Inputs
from xplat_engine.resolver.devices import resolve_hardware

ROOT = Path(__file__).resolve().parents[2]
G4 = "nucleo-g474re"
H7 = "stm32h743zi-ref"
U5 = "stm32u575zi-ref"


def resolve(board, claims, *, modules=None, target=None):
    return resolve_hardware({"claims": claims}, {"board": board, "revision": "contract-v1", **(target or {})},
                            modules or {}, Inputs(ROOT, ROOT))


def claim(resource, owner="app", **options):
    return dict(owner=owner, resource=resource, **options)


class HardwarePackages(unittest.TestCase):
    def test_six_configurations(self):
        cases = [
            ("stm32g071rb-ref", "stm32g071rbt6", "armv6-m", "cortex-m0plus", None, 128, 36),
            ("stm32f103rb-ref", "stm32f103rbt6", "armv7-m", "cortex-m3", None, 128, 20),
            ("stm32f407vg-ref", "stm32f407vgt6", "armv7e-m", "cortex-m4", "fpv4-sp-d16", 1024, 192),
            (G4, "stm32g474ret6", "armv7e-m", "cortex-m4", "fpv4-sp-d16", 512, 128),
            (H7, "stm32h743zit6", "armv7e-m", "cortex-m7", "fpv5-d16", 2048, 1056),
            (U5, "stm32u575zit6q", "armv8-m-main", "cortex-m33", "fpv5-sp-d16", 2048, 784),
        ]
        for board, chip, arch, cpu, fpu, flash, ram in cases:
            with self.subTest(board=board):
                pins = ["gpio.PA5", "timer.SYSTICK", "irq.SYSTICK", "irq.PENDSV", "irq.SVCALL"]
                plan = resolve(board, [claim(pin) for pin in pins])
                hw = plan["hardware"]
                self.assertEqual(hw["part"]["id"], chip)
                self.assertEqual(hw["architecture"]["id"], arch)
                caps = hw["core"]["capabilities"]
                self.assertEqual(caps["cpu"], cpu)
                self.assertEqual(caps.get("fpu_type"), fpu)
                self.assertEqual(caps["fpu"], fpu is not None)
                self.assertEqual(caps["trustzone"], board == U5)
                self.assertEqual(caps["dcache"], board == H7)
                self.assertEqual(hw["memory"]["flash"]["size"], flash * 1024)
                self.assertEqual(max(erase_boundaries(hw["memory"]["flash"])), flash * 1024)
                self.assertTrue(hw["soc"]["capabilities"]["cmsis_device"].lower().startswith(chip[:9]))
                self.assertEqual(sum(region["size"] for region in hw["memory"].values()
                                     if region["usage"] == "sram" and "alias_of" not in region), ram * 1024)
                self.assertEqual(plan["resource_assignments"]["gpio.PA5"]["owner"], "app")
                with self.assertRaisesRegex(ValueError, "PA13.*swd.*app"):
                    resolve(board, [claim("gpio.PA13")])
        with self.assertRaisesRegex(ValueError, "unknown resource"):
            resolve("stm32g071rb-ref", [claim("fdcan.FDCAN1")])

    def test_non_uniform_sectors_and_dual_bank(self):
        flash = resolve("stm32f407vg-ref", [])["hardware"]["memory"]["flash"]
        offsets = erase_boundaries(flash)
        self.assertEqual(sorted(offsets)[:7], [n * 1024 for n in (0, 16, 32, 48, 64, 128, 256)])
        self.assertNotIn(80 * 1024, offsets)
        self.assertEqual(len(offsets), 13)
        with self.assertRaisesRegex(ValueError, "erase geometry"):
            erase_boundaries(dict(flash, size=4096 * 1024))
        with self.assertRaisesRegex(ValueError, "erase bank"):
            erase_boundaries(dict(flash, erase=[dict(flash["erase"][0], bank=2)]))
        flash = resolve(G4, [])["hardware"]["memory"]["flash"]
        self.assertEqual([row["bank"] for row in flash["erase"]], [1, 2])
        self.assertEqual(len(erase_boundaries(flash)), 257)

    def test_adc_trigger_and_timer_owner(self):
        trigger = claim("trigger.ADC1_INJECTED", source="timer.TIM1.TRGO")
        pwm = claim("timer.TIM1.CH1", frequency_hz=20000, requires={"deadtime": True, "complementary": True})
        plan = resolve(G4, [claim("adc.ADC1"), claim("irq.ADC1_2"), pwm, trigger])
        self.assertEqual(plan["resource_assignments"]["timer.TIM1.CH1"]["period_counts"], 800)
        with self.assertRaisesRegex(ValueError, "unallocated trigger"):
            resolve(G4, [trigger])
        with self.assertRaisesRegex(ValueError, "unavailable trigger"):
            resolve(G4, [pwm, dict(trigger, source="timer.TIM3.TRGO")])
        with self.assertRaisesRegex(ValueError, "app conflicts with sensor"):
            resolve(G4, [claim("adc.ADC1"), claim("adc.ADC1", "sensor")])
