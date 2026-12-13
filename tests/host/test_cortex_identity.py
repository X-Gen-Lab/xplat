"""Cross-package substitutions must fail even before starting GNU tools."""
import copy
import json
from pathlib import Path
import shutil
import tempfile
import unittest

from xplat_engine.backends.inputs import check_cortex_symbol
from xplat_engine.catalog.hardware import load_hardware
from xplat_engine.catalog.stm32 import check_package
from xplat_engine.model.manifest import Inputs
from xplat_engine.resolver import resolve
from xplat_engine.resolver.cortex_layout import partition_layout


ROOT = Path(__file__).resolve().parents[2]


def hardware(name):
    return load_hardware({}, {"board": name, "revision": "contract-v1"}, Inputs(ROOT, ROOT))


class PackageTests(unittest.TestCase):
    def test_physical_substitutions_under_the_same_package(self):
        good = hardware("nucleo-g474re")
        for path, value in (
                ("part/memory/flash/size", 1024 * 1024),
                ("part/memory/sram1/origin", 0x20040000),
                ("part/memory/ccm-bus-alias/alias_of", "sram1"),
                ("soc/pins/gpio.PA0", 100),
                ("soc/peripherals/uart.USART1/pinmux/tx/gpio.PA9", [8]),
                ("soc/adc_channels/adc.ADC1/1", "gpio.PA5"),
                ("soc/interrupts/irq.ADC1_2", 99),
                ("soc/dma_mux/dmamux1/adc.ADC1.regular", 99),
                ("soc/timers/TIM1/clock", "apb1"),
                ("soc/clocks/cpu/max_hz", 180000000)):
            with self.subTest(path=path):
                hw = copy.deepcopy(good)
                node = hw
                *keys, last = path.split("/")
                for key in keys:
                    node = node[key]
                node[last] = value
                with self.assertRaisesRegex(ValueError, "reviewed package") as error:
                    check_package(hw, Inputs(ROOT, ROOT))
                self.assertIn(path.replace("/", "."), str(error.exception))
                self.assertIn(f"got {value!r}", str(error.exception))

    def test_board_must_match_each_reset_clock(self):
        for board in ("nucleo-g474re", "stm32g071rb-ref", "stm32f103rb-ref",
                      "stm32f407vg-ref", "stm32h743zi-ref", "stm32u575zi-ref"):
            good = hardware(board)
            check_package(good, Inputs(ROOT, ROOT))
            for clock in good["clocks"]:
                with self.subTest(board=board, clock=clock):
                    hw = copy.deepcopy(good)
                    hw["clocks"][clock] //= 2
                    with self.assertRaisesRegex(ValueError, "clock[.]" + clock):
                        check_package(hw, Inputs(ROOT, ROOT))
                    del hw["clocks"][clock]
                    with self.assertRaisesRegex(ValueError, "clock[.]" + clock):
                        check_package(hw, Inputs(ROOT, ROOT))

    def test_external_storage_cannot_invent_boot_banks_or_cpu_aliases(self):
        ref = hardware("stm32g071rb-ref")
        target = {"board": ref["board"]["id"], "revision": "contract-v1"}
        board = dict(ref["board"], part="@xplat/platform/hardware/parts/stm32g071rbt6.json",
                     storage={"flash_bytes": 8 << 20, "psram_bytes": 0})
        region = dict(space="unified", origin=0x60000000, size=36864)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)

            def assemble(**attributes):
                board["memory"] = {"external": dict(region, **attributes)}
                (root / "carrier.json").write_text(json.dumps(board))
                inputs = Inputs(root, ROOT)
                hw = load_hardware({"board": "carrier.json"}, target, inputs)
                check_package(hw, inputs)
                return hw

            good = assemble(usage="other")
            self.assertEqual(assemble()["memory"], good["memory"])
            self.assertEqual(good["storage"], board["storage"])
            self.assertEqual(good["memory"]["sram1"], ref["memory"]["sram1"])
            self.assertEqual(good["memory"]["external"]["origin"], region["origin"])
            for attributes in (dict(usage="sram"), dict(usage="flash"), dict(usage="sram", alias_of="sram1")):
                with self.subTest(attributes=attributes), self.assertRaisesRegex(ValueError, "external.*on-chip"):
                    assemble(**attributes)

    def test_relocated_silicon_and_custom_assembly(self):
        target = {"board": "carrier", "revision": "r2"}
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            ref = hardware("stm32g071rb-ref")
            board = dict(ref["board"], id="carrier", revision="r2", part="chip.json")
            board["reserved"]["test-point"] = ["gpio.PA5"]
            chip = dict(ref["part"], soc="die.json")
            chip["pins"].reverse()
            soc = dict(ref["soc"], core="@xplat/platform/hardware/cores/" + Path(ref["soc"]["core"]).name)
            for name, doc in (("board", board), ("chip", chip), ("die", soc)):
                (root / (name + ".json")).write_text(json.dumps(doc))
            inputs = Inputs(root, ROOT)
            hw = load_hardware({"board": "board.json"}, target, inputs)
            check_package(hw, inputs)
            self.assertIn("board.carrier.test-point", hw["reserved"]["gpio.PA5"])
            chip["memory"]["sram1"]["size"] = 262144
            (root / "chip.json").write_text(json.dumps(chip))
            inputs = Inputs(root, ROOT)
            with self.assertRaisesRegex(ValueError, "sram1.size: expected 36864, got 262144"):
                check_package(load_hardware({"board": "board.json"}, target, inputs), inputs)

    def test_all_owners_reject_shifted_stack_before_tool_selection(self):
        hw = hardware("nucleo-g474re")
        board = dict(hw["board"], part="chip.json")
        chip = dict(hw["part"], soc="@xplat/platform/hardware/socs/stm32g474.json")
        chip["memory"]["sram1"]["origin"] = 0x20040000
        for example in ("stm32", "native/zephyr-stm32", "native/cube-project", "hardware/dual-uart"):
            with self.subTest(example=example), tempfile.TemporaryDirectory() as directory:
                root = Path(directory) / "outside"
                shutil.copytree(ROOT / "examples" / example, root)
                project = root / "project.json"
                spec = json.loads(project.read_bytes())
                spec.setdefault("hardware", {})["board"] = "carrier.json"
                project.write_text(json.dumps(spec))
                (root / "carrier.json").write_text(json.dumps(board))
                (root / "chip.json").write_text(json.dumps(chip))
                with self.assertRaisesRegex(ValueError, "stm32g474ret6.*reviewed package"):
                    resolve(project, ROOT)

    def test_legacy_board_cannot_drop_or_rename_the_part_to_move_a_pin(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "external"
            shutil.copytree(ROOT / "examples/hardware/dual-uart", root)
            project = root / "project.json"
            spec = json.loads(project.read_bytes())
            spec["hardware"].update(board="board.json", claims=[{"owner": "second-owner", "resource": "gpio.PA0"}])
            project.write_text(json.dumps(spec))
            hw = hardware("nucleo-g474re")
            board, chip, soc = hw["board"], hw["part"], hw["soc"]
            board["part"], chip["soc"] = "part.json", "soc.json"
            soc["core"] = "@xplat/platform/hardware/cores/cortex-m4f.json"
            pins = soc["pins"]
            pins["gpio.PA9"], pins["gpio.PA0"] = pins["gpio.PA0"], pins["gpio.PA9"]
            for variant in ("alias", "direct", "unlabelled"):
                if variant == "alias":
                    chip["id"] = "g474ret6"
                elif variant == "direct":
                    del board["part"]
                    board["soc"] = "soc.json"
                    soc["memory"] = chip["memory"]
                else:
                    soc["id"] = "carrier"
                    del soc["capabilities"]["cmsis_device"]
                for name, doc in (("board", board), ("part", chip), ("soc", soc)):
                    (root / (name + ".json")).write_text(json.dumps(doc))
                with self.subTest(variant=variant), self.assertRaisesRegex(ValueError, "reviewed package"):
                    resolve(project, ROOT)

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
