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


class ResourceOwnership(unittest.TestCase):
    def test_channel_to_gpio_and_dma_mux(self):
        adc = claim("adc.ADC1", requires={"channel": 1})
        dma = claim("dma.DMA1_CH1", request="adc.ADC1.regular", requires={"bank": "sram1", "offset": 0,
                                                                         "bytes": 32, "width": 2})
        result = resolve(G4, [adc, dma])["resource_assignments"]
        self.assertEqual(result["gpio.PA0"]["owner"], "app")
        self.assertEqual(result["dma.DMA1_CH1"]["selector"], 5)
        self.assertEqual(result["dma.DMA1_CH1"]["mux"], "dmamux1")
        with self.assertRaisesRegex(ValueError, "gpio.PA0.*app.*line"):
            resolve(G4, [adc, claim("gpio.PA0", "line")])
        with self.assertRaisesRegex(ValueError, "unavailable ADC channel"):
            resolve(G4, [dict(adc, requires={"channel": 99})])
        with self.assertRaisesRegex(ValueError, "conflicts with logger"):
            resolve(G4, [dma, dict(dma, resource="dma.DMA1_CH2", owner="logger")])
        with self.assertRaisesRegex(ValueError, "dma1 cannot reach ccm"):
            resolve(G4, [dict(dma, requires=dict(dma["requires"], bank="ccm"))])
        alias = dict(dma, requires=dict(dma["requires"], bank="ccm-bus-alias"))
        result = resolve(G4, [alias])["resource_assignments"]["dma.DMA1_CH1"]
        self.assertEqual(result["buffer"]["physical"], "ccm")
        self.assertEqual(result["buffer"]["address"], 0x20018000)
        with self.assertRaisesRegex(ValueError, "physical overlap in ccm"):
            resolve(G4, [alias, claim("memory.scratch", requires={"bank": "ccm", "offset": 1, "bytes": 4})])

    def test_h7_cache_alignment_and_tcm(self):
        options = dict(bank="axi", offset=32, bytes=96, width=4, cache="maintenance")
        def allocate(**changes):
            return resolve(H7, [claim("dma.DMA1_STREAM0", request="uart.USART2.rx",
                                      requires={**options, **changes})])["resource_assignments"]["dma.DMA1_STREAM0"]
        self.assertEqual(allocate()["selector"], 43)
        self.assertEqual(allocate()["buffer"]["address"], 0x24000020)
        self.assertEqual(allocate(bank="sram2")["buffer"]["address"], 0x30020020)
        for kwargs, pattern in [
                (dict(bank="itcm"), "cannot reach itcm"), (dict(bank="dtcm"), "cannot reach dtcm"),
                (dict(bank="flash"), "cannot reach flash"), (dict(cache="coherent"), "cache maintenance"),
                (dict(bytes=95), "32-byte aligned"), (dict(offset=4), "32-byte aligned"),
                (dict(offset=524288), "offset"), (dict(bytes=True), "bytes"), (dict(width=3), "transfer width")]:
            with self.subTest(kwargs=kwargs), self.assertRaisesRegex(ValueError, pattern):
                allocate(**kwargs)

    def test_partitions_and_security_context(self):
        boot = claim("memory.boot", requires=dict(bank="flash", offset=0, bytes=32768, execute=True))
        app = claim("memory.app", requires=dict(bank="flash", offset=32768, bytes=229376))
        self.assertEqual(resolve(G4, [app, boot])["resource_assignments"]["memory.app"]["window"]["address"],
                         0x08008000)
        for offset, error in [(32767, "erase boundary"), (16384, "physical overlap"), (409600, "bytes")]:
            with self.assertRaisesRegex(ValueError, error):
                resolve(G4, [boot, dict(app, requires=dict(app["requires"], offset=offset))])
        with self.assertRaisesRegex(ValueError, "linked image layout"):
            resolve(G4, [boot], target={"source_sdk": {}})
        with self.assertRaisesRegex(ValueError, "cannot execute"):
            resolve("stm32f407vg-ref", [dict(boot, requires=dict(boot["requires"], bank="ccm"))])
        with self.assertRaisesRegex(ValueError, "invalid execution security"):
            resolve(G4, [boot], target={"abi": {"security_domain": "secure"}})
        with self.assertRaisesRegex(ValueError, "secure access denied"):
            resolve(U5, [boot], target={"abi": {"security_domain": "secure"}})
        resolve(U5, [boot], target={"abi": {"security_domain": "nonsecure"}})

    def test_tick_and_inverse_irq_priority(self):
        with self.assertRaisesRegex(ValueError, "SYSTICK.*hal.*kernel"):
            resolve(G4, [claim("timer.SYSTICK", "hal"), claim("irq.SYSTICK", "kernel")])
        kernel = {"id": "rt", "hardware_claims": [{"resource": "timer.SYSTICK"},
                  {"resource": "irq.SYSTICK", "requires": {"priority": 15, "kernel_priority_min": 5}}]}
        wake = claim("irq.ADC1_2", requires={"priority": 5, "kernel": True})
        fast = dict(wake, requires={"priority": 2, "kernel": True})
        resolve(G4, [wake], target=kernel)
        resolve(G4, [dict(fast, requires={"priority": 2, "kernel": False})], target=kernel)
        with self.assertRaisesRegex(ValueError, "not permitted"):
            resolve(G4, [fast], target=kernel)
        with self.assertRaisesRegex(ValueError, "not permitted"):
            resolve(G4, [wake])
        with self.assertRaisesRegex(ValueError, "only the target"):
            resolve(G4, [claim("irq.ADC1_2", requires={"priority": 10, "kernel_priority_min": 1})])
        with self.assertRaisesRegex(ValueError, "priority"):
            resolve("stm32g071rb-ref", [claim("irq.SYSTICK", requires={"priority": 4})])


class RuntimePolicy(unittest.TestCase):
    def test_port_policy_matches_firmware_and_claims(self):
        from xplat_engine.model.freertos import kernel_config
        modules = {"runtime.cortex-rtos": {"hardware_claims": [{"resource": "irq.SYSTICK"}]}}
        target = {"domain": "freertos", "source_sdk": {}}
        def test_level(level):
            return resolve(G4, [claim("irq.EXTI0", requires={"priority": level, "kernel": True})],
                           target=target, modules=modules)
        record = test_level(5)["resource_assignments"]["irq.SYSTICK"]
        self.assertEqual((record["priority"], record["kernel_priority_min"]), (15, 5))
        self.assertIn("configMAX_SYSCALL_INTERRUPT_PRIORITY 80", kernel_config("cortex-m4", 4))
        with self.assertRaisesRegex(ValueError, "not permitted"):
            test_level(4)
        self.assertNotIn("MAX_SYSCALL", kernel_config("cortex-m0plus", 2))

    def test_exclusive_claims_cannot_be_rewired(self):
        trigger = claim("trigger.ADC1_REGULAR", source="timer.TIM1.TRGO")
        with self.assertRaisesRegex(ValueError, "trigger sink"):
            resolve(G4, [claim("timer.TIM1"), claim("adc.ADC1", "other"), trigger])
        with self.assertRaisesRegex(ValueError, "conflicts with motor"):
            resolve(G4, [claim("dma.DMA1_CH1", request="adc.ADC1.regular"), claim("adc.ADC1", "motor")])
