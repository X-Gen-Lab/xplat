"""Cross-package substitutions must fail even before starting GNU tools."""
import copy
from pathlib import Path
import unittest

from xplat_engine.backends.inputs import check_cortex_symbol
from xplat_engine.catalog.hardware import load_hardware
from xplat_engine.catalog.stm32 import check_package
from xplat_engine.model.manifest import Inputs
from xplat_engine.resolver.cortex_layout import partition_layout


ROOT = Path(__file__).resolve().parents[2]


def hardware(name):
    return load_hardware({}, {"board": name, "revision": "contract-v1"}, Inputs(ROOT, ROOT))


class PackageTests(unittest.TestCase):
    def test_macro_core_and_fp_substitutions(self):
        good = hardware("nucleo-g474re")
        self.assertEqual(check_package(good, Inputs(ROOT, ROOT))["jlink"], "STM32G474RE")
        for layer, key, value in (("soc", "cmsis_device", "STM32G471xx"), ("core", "cpu", "cortex-m7"),
                                  ("core", "fpu_type", "fpv5-d16")):
            candidate = copy.deepcopy(good)
            candidate[layer]["capabilities"][key] = value
            with self.assertRaisesRegex(ValueError, "reviewed package"):
                check_package(candidate, Inputs(ROOT, ROOT))

    def test_incomplete_catalog_names_the_missing_review(self):
        from unittest.mock import patch
        inputs = Inputs(ROOT, ROOT)
        missing = {"schema": 1, "parts": {"stm32g474ret6": {}}}
        with patch.object(inputs, "document", return_value=missing):
            with self.assertRaisesRegex(ValueError, "missing ABI or probe review digest"):
                check_package(hardware("nucleo-g474re"), inputs)

    def test_nonsecure_link_rejects_secure_load_stack_or_buffers(self):
        for bank in ("flash", "sram1", "sram2"):
            hw = hardware("stm32u575zi-ref")
            hw["memory"][bank]["security"] = "secure"
            with self.assertRaisesRegex(ValueError, "nonsecure"):
                partition_layout({"dma_bank": "sram2"}, "app", hw, "sram1")

    def test_weak_symbol_override_requires_ownership(self):
        plan = dict(domain="freertos", packages={"app": {"kind": "component"}, "kernel": {"kind": "provider"},
                                                 "uart": {"kind": "provider"}},
                    resource_assignments={"irq.USART2": {"owner": "uart"}, "irq.SYSTICK": {"owner": "kernel"}})
        check_cortex_symbol(plan, "uart", "USART2_IRQHandler")
        check_cortex_symbol(plan, "kernel", "HAL_GetTick")
        for symbol in ("HAL_IncTick", "HAL_GetTick", "SysTick_Handler", "USART2_IRQHandler", "__wrap_main"):
            with self.assertRaisesRegex(ValueError, "unauthorized"):
                check_cortex_symbol(plan, "app", symbol)
        with self.assertRaisesRegex(ValueError, "unauthorized"):
            check_cortex_symbol(plan, "uart", "USART1_IRQHandler")
