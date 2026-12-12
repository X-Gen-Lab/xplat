"""M3 board facts, typed ports, ownership, generated bindings and consumer linking."""
import copy
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from xplat_engine.resolver import devices
from xplat_engine.catalog.hardware import check_rule, load_hardware, memory_map
from xplat_engine.model.manifest import Inputs
from xplat_engine.resolver import resolve

ROOT = Path(__file__).resolve().parents[2]
EXAMPLE = ROOT / "examples/hardware/dual-uart"
RESERVATIONS = ROOT / "tests/fixtures/hardware/control-reservations.json"
BOARD = ROOT / "platform/hardware/boards/nucleo-g474re/contract-v1.json"
TARGET = {"board": "nucleo-g474re", "revision": "contract-v1"}


def read(path):
    return json.loads(path.read_bytes())


class DevicePlanTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.product = read(EXAMPLE / "project.json")["hardware"]
        self.product["claims"] = read(RESERVATIONS)
        self.inputs = Inputs(self.root, ROOT)
        self.modules = {m["id"]: m for m in [
            read(EXAMPLE / "app/component.json"), read(ROOT / "platform/providers/device/stm32g4-uart/provider.json")]}

    def resolve(self):
        # Each edited consumer manifest starts an independent resolution, as in the public CLI.
        self.inputs = Inputs(self.inputs.roots["project"], self.inputs.roots["platform"])
        return devices.resolve_hardware(self.product, TARGET, self.modules, self.inputs)

    def test_board_graph_binding_resources_and_init_order(self):
        result = self.resolve()
        self.assertEqual(len(self.inputs.paths), 5)
        self.assertEqual(result["hardware"]["core"]["id"], "cortex-m4f")
        self.assertEqual(result["hardware"]["memory"]["sram1"]["size"], 81920)
        self.assertEqual(result["initialization"], ["console", "drive"])
        bound = result["device_bindings"]
        self.assertEqual(bound["ports"]["product.diagnostics"]["motor"], "drive")
        self.assertEqual(bound["instances"]["console"]["instance"], "uart.USART2")
        resources = result["resource_assignments"]
        self.assertEqual(resources["gpio.PA9"], {"owner": "drive"})
        self.assertEqual(resources["timer.TIM1.CH2"]["period_counts"], 800)
        self.assertEqual(resources["trigger.ADC1_REGULAR"]["source"], "timer.TIM1.TRGO")
        self.assertEqual(resources["dma.DMA1_CH1"]["request"], "uart.USART2.tx")
        self.assertIn("xp_device_drive", result["generated"]["generated/xp_devices.c"])

    def test_physical_identity_and_detect_changed_input(self):
        self.inputs = Inputs(self.root, self.root)
        shutil.copytree(ROOT / "platform/hardware", self.root / "platform/hardware")
        plan = self.resolve()
        first = dict(self.inputs.digests)
        board = self.root / "platform/hardware/boards/nucleo-g474re/contract-v1.json"
        data = read(board)
        data["clocks"]["apb1"] = 8000000
        board.write_text(json.dumps(data))
        self.assertNotEqual(plan["generated"], self.resolve()["generated"])
        self.assertNotEqual(self.inputs.digests, first)
        data["revision"] = "other"
        board.write_text(json.dumps(data))
        with self.assertRaisesRegex(ValueError, "other.*contract-v1"):
            self.resolve()
        self.product["board"] = str(board)
        with self.assertRaisesRegex(ValueError, "relative"):
            self.resolve()
        self.product["board"] = "../../wrong.json"
        with self.assertRaisesRegex(ValueError, "escapes"):
            self.resolve()

    def test_project_owned_hardware_package_and_empty_device_set(self):
        shutil.copytree(ROOT / "platform/hardware", self.root / "my-board-pack")
        self.product = {"board": "my-board-pack/boards/nucleo-g474re/contract-v1.json"}
        self.modules.clear()
        resolved = self.resolve()
        self.assertFalse(resolved["generated"])
        self.assertEqual(len(self.inputs.paths), 5)
        self.assertTrue(all(key.startswith("project/my-board-pack/") for key in self.inputs.paths))
        self.product.clear()
        self.assertTrue(self.resolve()["hardware"]["soc"])
        self.product["board"] = 1
        with self.assertRaisesRegex(ValueError, "manifest path"):
            self.resolve()

    def test_external_board_imports_installed_part_and_strict_board_parent(self):
        board = read(BOARD)
        board["part"] = "@xplat/platform/hardware/parts/stm32g474ret6.json"
        self.product["board"] = "myboard.json"
        path = self.root / "myboard.json"
        path.write_text(json.dumps(board))
        self.assertEqual(self.resolve()["hardware"]["part"]["package"], "LQFP64")
        self.assertIn("project/myboard.json", self.inputs.digests)
        self.assertIn("platform/platform/hardware/socs/stm32g474.json", self.inputs.digests)
        for extra in ["soc", "neither"]:
            changed = dict(board)
            if extra == "soc":
                changed["soc"] = board["part"]
            else:
                del changed["part"]
            path.write_text(json.dumps(changed))
            with self.assertRaisesRegex(ValueError, "one part or SoC"):
                self.resolve()

    def test_optional_part_filters_and_implicit_uart_clock_claim(self):
        self.inputs = Inputs(self.root, self.root)
        shutil.copytree(ROOT / "platform/hardware", self.root / "platform/hardware")
        package = self.root / "platform/hardware/parts/stm32g474ret6.json"
        part = read(package)
        del part["pins"], part["peripherals"]
        package.write_text(json.dumps(part))
        plan = self.resolve()
        self.assertEqual(plan["resource_assignments"]["clock.apb1"]["owners"], ["console"])
        self.assertEqual(plan["resource_assignments"]["clock.apb2"]["owners"], ["control-pwm", "drive"])

    def test_sparse_packages_and_timer_parent_refusal(self):
        for board in ["atmega328p-16mhz-ref", "esp32-s3-devkitc-1", "linux-x86-64"]:
            target = {"board":board, "revision":"contract-v1"}
            with self.subTest(board=board):
                hw = devices.resolve_hardware({},target,{},self.inputs)["hardware"]
                self.assertEqual(hw["board"]["id"],board)
                self.assertNotIn("part",hw)
        self.product["claims"].insert(0, {"owner":"whole-timer","resource":"timer.TIM1"})
        with self.assertRaisesRegex(ValueError,"whole-timer.*control-pwm"):
            self.resolve()

    def test_external_soc_clock_pin_and_catalog_rejections(self):
        self.inputs = Inputs(self.root, self.root)
        shutil.copytree(ROOT / "platform/hardware", self.root / "platform/hardware")
        root = self.root / "platform/hardware"
        cases = [
            ("architectures/armv7e-m", ("c_byte_bits",), True), ("architectures/armv7e-m", ("endianness",), "bogus"),
            ("architectures/armv7e-m", ("address_spaces",), []), ("cores/cortex-m4f", ("capabilities",), {"fpu":[]}),
            ("socs/stm32g474", ("timers","TIM1","prescalers"), []),
            ("socs/stm32g474", ("timers","TIM1","channels"), ["CH1","CH1"]),
            ("socs/stm32g474", ("timers","TIM1","complementary"), ["CH5"]),
            ("socs/stm32g474", ("timers","TIM1","parameters"), {"width_bits":0}),
            ("socs/stm32g474", ("peripherals","uart.USART1","selector"), -1),
            ("socs/stm32g474", ("peripherals","uart.USART1","parameters","baudrate"), {"min":10,"max":1}),
            ("socs/stm32g474", ("peripherals","uart.USART1","parameters","parity"), {"values":["none",1]}),
            ("socs/stm32g474", ("peripherals","uart.USART1","clock"), "unknown"),
            ("socs/stm32g474", ("peripherals","uart.USART1","contract"), "name@0"),
            ("socs/stm32g474", ("pins","gpio.PA10"), 9),
            ("socs/stm32g474", ("triggers","trigger.ADC1_REGULAR","sources"), ["timer.UNKNOWN.trgo"]),
            ("socs/stm32g474", ("dma","dma.DMA1_CH1","requests"), {"invalid":1}),
            ("boards/nucleo-g474re/contract-v1", ("clocks","apb2"), 180000000),
            ("boards/nucleo-g474re/contract-v1", ("routes","link","pins","tx"), "gpio.UNKNOWN"),
            ("boards/nucleo-g474re/contract-v1", ("routes","link","instance"), "uart.UNKNOWN"),
            ("boards/nucleo-g474re/contract-v1", ("routes","link","function"), -1),
            ("boards/nucleo-g474re/contract-v1", ("part",), None),
            ("parts/stm32g474ret6", ("pins",), ["gpio.PZ99"]), ("parts/stm32g474ret6", ("package",), ""),
        ]
        for file, keys, value in cases:
            with self.subTest(file=file, keys=keys, value=value):
                path = root / (file + ".json")
                original = path.read_bytes()
                data = json.loads(original)
                node = data
                for key in keys[:-1]:
                    node = node[key]
                node[keys[-1]] = value
                path.write_text(json.dumps(data))
                with self.assertRaises(ValueError):
                    self.resolve()
                path.write_bytes(original)

    def test_soc_checks_signal_and_alternate_function_against_board_route(self):
        self.inputs = Inputs(self.root, self.root)
        shutil.copytree(ROOT / "platform/hardware", self.root / "platform/hardware")
        path = self.root / "platform/hardware/boards/nucleo-g474re/contract-v1.json"
        baseline = read(path)
        for edit, pattern in [("pad", "gpio.PA9"), ("function", "AF6"), ("signal", "cts")]:
            with self.subTest(edit=edit):
                board = copy.deepcopy(baseline)
                route = board["routes"]["link"]
                if edit == "pad":
                    route["pins"]["tx"] = "gpio.PA9"
                elif edit == "function":
                    route["function"] = 6
                else:
                    route["pins"]["cts"] = route["pins"].pop("rx")
                path.write_text(json.dumps(board))
                with self.assertRaisesRegex(ValueError, "contract-v1.*link.*USART2.*" + pattern):
                    self.resolve()

    def test_duplicate_provider_selectors_and_part_excluded_dma_source(self):
        self.inputs = Inputs(self.root, self.root)
        shutil.copytree(ROOT / "platform/hardware", self.root / "platform/hardware")
        root = self.root / "platform/hardware"
        soc = root / "socs/stm32g474.json"
        original = soc.read_bytes()
        data = json.loads(original)
        data["peripherals"]["uart.USART2"]["selector"] = 1
        soc.write_text(json.dumps(data))
        with self.assertRaisesRegex(ValueError, "contract-v1.*selector 1.*USART1.*USART2"):
            self.resolve()
        soc.write_bytes(original)
        part = root / "parts/stm32g474ret6.json"
        data = read(part)
        data["peripherals"] = ["uart.USART2"]
        part.write_text(json.dumps(data))
        board = root / "boards/nucleo-g474re/contract-v1.json"
        data = read(board)
        del data["routes"]["extension"]
        board.write_text(json.dumps(data))
        del self.product["devices"]["drive"]
        self.product["bindings"]["product.diagnostics"]["motor"] = "console"
        self.product["claims"] = [{"resource":"dma.DMA1_CH1","owner":"sample","request":"uart.USART1.rx"}]
        with self.assertRaisesRegex(ValueError, "sample.*DMA1_CH1.*USART1.rx"):
            self.resolve()
        self.product["claims"][0]["request"] = "uart.USART2.rx"
        with self.assertRaisesRegex(ValueError, "DMA.*USART2.rx conflicts with console"):
            self.resolve()
        self.product["claims"][0]["owner"] = "console"
        self.assertEqual(self.resolve()["resource_assignments"]["dma.DMA1_CH1"]["owner"], "console")

    def test_single_dma_request_owner_across_channels(self):
        self.product["claims"].append({"owner":"logger","resource":"dma.DMA1_CH2","request":"uart.USART2.tx"})
        with self.assertRaisesRegex(ValueError, "uart.USART2.tx.*console.*DMA1_CH1.*logger.*DMA1_CH2"):
            self.resolve()
        self.product["claims"][-1]["request"] = "uart.USART2.rx"
        with self.assertRaisesRegex(ValueError, "DMA.*USART2.rx conflicts with console"):
            self.resolve()
        self.product["claims"][-1]["owner"] = "console"
        self.assertEqual(self.resolve()["resource_assignments"]["dma.DMA1_CH2"]["owner"], "console")

    def test_hardware_fact_wrong_kind_or_fields(self):
        self.inputs = Inputs(self.root, self.root)
        shutil.copytree(ROOT / "platform/hardware", self.root / "platform/hardware")
        path = self.root / "platform/hardware/boards/nucleo-g474re/contract-v1.json"
        for entry in [[], {**read(BOARD), "extra": 1}, {**read(BOARD), "schema":True},
                      {**read(BOARD), "kind":"soc"}, {**read(BOARD), "id":"Invalid Board"}]:
            with self.subTest(entry=entry):
                path.write_text(json.dumps(entry))
                with self.assertRaises(ValueError):
                    self.resolve()

    def test_memory_uses_address_spaces_and_detects_overlaps(self):
        base = {"origin":0, "size":256, "space":"code"}
        soc, arch = {"memory":{"a":base}}, {"address_spaces":["code","xdata"]}
        for other, pattern in [({"b":{**base,"origin":16}}, "overlapping"),
                               ({"a":base}, "duplicate"), ({"b":{**base,"space":"wrong"}}, "space"),
                               ({"b":{**base,"space":"xdata","size":0}}, "size"),
                               ({"b":{**base,"space":"xdata","usage":"invalid"}}, "usage")]:
            with self.subTest(other=other), self.assertRaisesRegex(ValueError, pattern):
                memory_map(soc, {"memory":other}, arch, "mcs51")
        self.assertEqual(len(memory_map(soc, {"memory":{"x":{**base,"space":"xdata"}}}, arch, "mcs51")),2)
        self.assertEqual(len(memory_map(soc, {"memory":{"next":{**base,"origin":256}}}, arch, "mcs51")),2)

    def test_typed_capability_and_baud_constraints(self):
        selected = self.product["devices"]["drive"]
        old = copy.deepcopy(selected)
        for params, message in [
            ({"baudrate":True}, "baudrate"), ({"baudrate":1}, "cannot supply"), ({"baudrate":9000000}, "baudrate"),
            ({"data_bits":7}, "data_bits"), ({"parity":"even"}, "parity"), ({"channels":1}, "channels")
        ]:
            with self.subTest(params=params), self.assertRaisesRegex(ValueError, "drive.*" + message):
                selected["params"].update(params)
                self.resolve()
            selected.update(copy.deepcopy(old))
        del selected["params"]["parity"]
        with self.assertRaisesRegex(ValueError,"parity=none"):
            self.resolve()
        selected.update(copy.deepcopy(old))
        req = self.modules["product.diagnostics"]["device_requires"]["motor"]
        for wanted in [{"min":70000},{"max":1000},{"values":[57601,57602]},True]:
            with self.subTest(wanted=wanted), self.assertRaisesRegex(ValueError, "motor.*drive.*baudrate"):
                req["params"]["baudrate"] = wanted
                self.resolve()
        req["params"] = {"bogus":True}
        with self.assertRaisesRegex(ValueError, "missing parameter bogus"):
            self.resolve()
        req["params"] = {"baudrate":{"values":[57600,115200]}}
        self.resolve()
        for bogus in ({}, {"values":[]}, {"min":True}, {"from":1}):
            with self.assertRaises(ValueError):
                check_rule(bogus,"parameter")

    def test_missing_instance_provider_and_wrong_contract(self):
        del self.modules["stm32g4.uart"]
        with self.assertRaisesRegex(ValueError, "console.*provider"):
            self.resolve()
        self.modules["stm32g4.uart"] = {"provides":{"device.uart":2}}
        with self.assertRaisesRegex(ValueError, "device.uart@1"):
            self.resolve()
        self.modules["stm32g4.uart"]["provides"]["device.uart"] = 1
        self.modules["product.diagnostics"]["device_requires"]["debug"]["contract"] = "device.spi@1"
        with self.assertRaisesRegex(ValueError, "debug.*contract mismatch"):
            self.resolve()

    def test_board_instance_conflicts_and_unreachable_bindings(self):
        self.product["devices"]["drive"]["route"] = "link"
        with self.assertRaisesRegex(ValueError, "contract-v1.*USART2.*console.*drive"):
            self.resolve()
        self.product["devices"]["drive"]["route"] = "unknown"
        with self.assertRaisesRegex(ValueError, "drive.*unknown route"):
            self.resolve()
        self.product["devices"]["drive"]["route"] = "extension"
        bindings = self.product["bindings"]["product.diagnostics"]
        bindings["motor"] = "absent"
        with self.assertRaisesRegex(ValueError, "motor.*unknown logical"):
            self.resolve()
        bindings["motor"] = "console"
        with self.assertRaisesRegex(ValueError, "unbound devices.*drive"):
            self.resolve()
        del bindings["motor"]
        with self.assertRaisesRegex(ValueError, "aliases"):
            self.resolve()
        self.product["bindings"].clear()
        with self.assertRaisesRegex(ValueError, "module bindings"):
            self.resolve()

    def test_resource_clock_trigger_timer_dma_rejections_name_owners(self):
        baseline = copy.deepcopy(self.product["claims"])
        for extra, pattern in [
            ({"owner":"camera","resource":"gpio.PA2"}, "gpio.PA2.*console.*camera"),
            ({"owner":"speaker","resource":"timer.TIM1.CH3","frequency_hz":50}, "control-pwm.*20000.*speaker.*50"),
            ({"owner":"busy","resource":"timer.TIM1.CH1","frequency_hz":20000}, "CH1.*control-pwm.*busy"),
            ({"owner":"exclusive","resource":"timer.TIM1"}, "TIM1.*control-pwm.*exclusive"),
            ({"owner":"bad","resource":"timer.TIM1","frequency_hz":10}, "bad.*frequency"),
            ({"owner":"bad","resource":"timer.TIM1.CH4","frequency_hz":20000,"requires":{"complementary":True}}, "bad.*complementary"),
            ({"owner":"bad","resource":"timer.TIM1.CH3","frequency_hz":12345}, "bad.*exact frequency"),
            ({"owner":"bad","resource":"timer.TIM2.CH1","frequency_hz":500}, "bad.*unknown timer"),
            ({"owner":"bad","resource":"timer.TIM1.CH9","frequency_hz":500}, "bad.*unknown timer"),
            ({"owner":"other","resource":"dma.DMA1_CH1","request":"uart.USART2.tx"}, "DMA1_CH1.*console.*other"),
            ({"owner":"bad","resource":"dma.DMA1_CH2","request":"adc.ADC9"}, "bad.*unroutable DMA"),
            ({"owner":"bad","resource":"trigger.ADC1_REGULAR","source":"timer.TIM2.TRGO"}, "bad.*trigger source"),
            ({"owner":"other","resource":"trigger.ADC1_REGULAR","source":"timer.TIM1.TRGO"}, "sampler.*other"),
            ({"owner":"bad","resource":"clock.apb1","frequency_hz":{"min":32000000}}, "bad.*frequency_hz"),
            ({"owner":"bad","resource":"clock.pll","frequency_hz":1000000}, "bad.*clock unavailable"),
            ({"owner":"control-pwm","resource":"clock.apb2","frequency_hz":16000000}, "duplicate clock"),
            ({"owner":"bad","resource":"irq.EXAMPLE"}, "bad.*unknown resource"),
        ]:
            with self.subTest(extra=extra), self.assertRaisesRegex(ValueError,"nucleo-g474re@contract-v1.*" + pattern):
                self.product["claims"] = [*baseline, extra]
                self.resolve()
        self.product["claims"] = [baseline[2]]
        with self.assertRaisesRegex(ValueError, "sampler.*unallocated trigger"):
            self.resolve()
        self.product["claims"] = [{"owner":"clock","resource":"timer.TIM1"},baseline[2]]
        with self.assertRaisesRegex(ValueError, "trigger conflicts"):
            self.resolve()
        self.product["claims"][0]["owner"] = "sampler"
        with self.assertRaisesRegex(ValueError, "trigger sink"):
            self.resolve()
        self.product["claims"].append({"owner":"sampler","resource":"adc.ADC1"})
        self.resolve()

    def test_avr_discrete_and_st_timer_divisor(self):
        spec = {"parameters":{"width_bits":16}, "prescalers":[1,8,64,256,1024]}
        self.assertEqual(devices.timer_counts(spec,16000000,50,"TC1"),(8,40000))
        with self.assertRaisesRegex(ValueError,"unavailable divider"):
            devices.timer_counts({**spec,"prescalers":[1]},16000000,50,"TC1")
        self.assertEqual(devices.timer_counts({**spec, "prescalers":65536},16000000,50,"TIM1"),(5,64000))

    def test_init_dependencies_and_c_symbol_collision(self):
        self.product["devices"]["console"]["after"] = ["drive"]
        with self.assertRaisesRegex(ValueError,"initialization cycle.*console.*drive"):
            self.resolve()
        self.product["devices"]["console"]["after"] = ["missing"]
        with self.assertRaisesRegex(ValueError,"console.*unknown init"):
            self.resolve()
        devices_by_id = {"a-b":{"selector":1,"pins":{"tx":9,"rx":10},"function":7,"clock_hz":16,
                                  "params":{"baudrate":1},"divisor":16}}
        devices_by_id["a.b"] = devices_by_id["a-b"]
        with self.assertRaisesRegex(ValueError,"colliding generated C name"):
            devices.generate(devices_by_id,{},[],"board")
        del devices_by_id["a.b"]
        aliases = {"x":{"a-b":"a-b","a.b":"a-b"}}
        with self.assertRaisesRegex(ValueError,"colliding generated C name"):
            devices.generate(devices_by_id,aliases,[],"board")

    def test_reserved_gpio_and_peripheral_claims(self):
        self.product["claims"] = [{"owner":"indicator","resource":"gpio.PA5"}]
        self.assertEqual(self.resolve()["resource_assignments"]["gpio.PA5"]["owner"],"indicator")
        self.product["claims"] = []
        no_clock = load_hardware(self.product,TARGET,self.inputs)
        no_clock["clocks"].pop("apb1")
        with self.assertRaisesRegex(ValueError,"console.*apb1"):
            devices.resolve_hardware(self.product,TARGET,self.modules,self.inputs,model=no_clock)
        self.product["devices"].clear()
        self.product["bindings"].clear()
        self.product["claims"] = [{"owner":"claim","resource":"timer.TIM1.CH1","frequency_hz":500}]
        no_clock["clocks"].clear()
        with self.assertRaisesRegex(ValueError,"clock apb2"):
            devices.resolve_hardware(self.product,TARGET,{},self.inputs,model=no_clock)

    def test_different_well_formed_contract_and_incomplete_pinout(self):
        model = load_hardware(self.product,TARGET,self.inputs)
        model["soc"]["peripherals"]["uart.USART2"]["contract"] = "device.spi@1"
        self.modules["stm32g4.uart"]["provides"]["device.spi"] = 1
        with self.assertRaisesRegex(ValueError,"no static binding ABI"):
            devices.resolve_hardware(self.product,TARGET,self.modules,self.inputs,model=model)
        model["soc"]["peripherals"]["uart.USART2"]["contract"] = "device.uart@1"
        del model["board"]["routes"]["link"]["pins"]["tx"]
        with self.assertRaisesRegex(ValueError,"TX and RX"):
            devices.resolve_hardware(self.product,TARGET,self.modules,self.inputs,model=model)


class HardwareCLITests(unittest.TestCase):
    def test_g474_targets_reject_incompatible_reset_clocks(self):
        cases = (
            ("g474-bare", EXAMPLE, ("cpu", "apb1", "apb2")),
            ("g474-freertos", ROOT / "examples/communication", ("apb2",)),
        )
        for target, example, clocks in cases:
            with self.subTest(target=target), tempfile.TemporaryDirectory() as temp:
                consumer = Path(temp) / "consumer"
                shutil.copytree(example, consumer)
                project = consumer / "project.json"
                spec = read(project)
                spec.setdefault("hardware", {})["board"] = "board.json"
                project.write_text(json.dumps(spec))
                board = read(BOARD)
                board["part"] = "@xplat/platform/hardware/parts/stm32g474ret6.json"
                path = consumer / "board.json"
                path.write_text(json.dumps(board))
                plan, _ = resolve(project, ROOT, target=target)
                for clock in clocks:
                    self.assertIn("target." + target, plan["resource_assignments"]["clock." + clock]["owners"])
                    changed = dict(board, clocks=dict(board["clocks"], **{clock: 32000000}))
                    path.write_text(json.dumps(changed))
                    with self.assertRaisesRegex(ValueError, rf"target\.{target} clock\.{clock}.*16000000.*32000000"):
                        resolve(project, ROOT, target=target)

    def test_runtime_owns_its_wired_resources_and_clock(self):
        for target, provider, pin, timer, clock in [
                ("avr", "runtime.avr", "gpio.PB5", "timer.TC0", "cpu"),
                ("g474-freertos", "runtime.freertos", "gpio.PA5", "timer.SYSTICK", "apb1")]:
            with self.subTest(target=target), tempfile.TemporaryDirectory() as temp:
                folder = Path(temp) / "outside"
                shutil.copytree(ROOT / "examples/stream-transfer", folder)
                project = folder / "project.json"
                spec = read(project)
                plan, _ = resolve(project, ROOT, target=target)
                for resource in (pin, timer):
                    owner = "target.g474-freertos" if resource == "timer.SYSTICK" else provider
                    self.assertEqual(plan["resource_assignments"][resource]["owner"], owner)
                    spec["hardware"] = {"claims": [{"resource": resource, "owner": "product"}]}
                    project.write_text(json.dumps(spec))
                    with self.assertRaisesRegex(ValueError, rf"{resource}: {owner} conflicts with product"):
                        resolve(project, ROOT, target=target)
                self.assertEqual(plan["resource_assignments"]["clock." + clock]["owners"], [provider])
                board = plan["hardware"]["board"]
                parent = "part" if "part" in board else "soc"
                board[parent] = "@xplat/platform/hardware/" + board[parent].removeprefix("../../")
                board["clocks"][clock] = 8000000
                (folder / "board.json").write_text(json.dumps(board))
                spec["hardware"] = {"board": "board.json"}
                project.write_text(json.dumps(spec))
                with self.assertRaisesRegex(ValueError, rf"{provider} clock.{clock}.*16000000.*8000000"):
                    resolve(project, ROOT, target=target)

    def test_static_uart_alongside_executor_with_distinct_uart(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp) / "outside"
            shutil.copytree(EXAMPLE, folder)
            project = folder / "project.json"
            spec = read(project)
            spec["manifests"].extend(f"@xplat/platform/contracts/{name}/component.json"
                                     for name in ("core", "time", "device", "io", "execution"))
            del spec["hardware"]["devices"]["console"], spec["hardware"]["devices"]["drive"]["after"]
            del spec["hardware"]["bindings"]["product.diagnostics"]["debug"]
            module = folder / "app/component.json"
            app = read(module)
            del app["device_requires"]["debug"]
            app["requires"] = {"execution.work": 1, "device.uart-line": 1}
            module.write_text(json.dumps(app))
            for pins in ({}, {"device.uart": "stm32g4.uart", "device.uart-line": "runtime.freertos"}):
                spec["providers"] = pins
                project.write_text(json.dumps(spec))
                plan, _ = resolve(project, ROOT, target="g474-freertos")
                self.assertEqual(plan["providers"]["device.uart"], "stm32g4.uart")
                self.assertEqual(plan["providers"]["device.uart-line"], "runtime.freertos")
                self.assertEqual(plan["resource_assignments"]["uart.USART1"]["owner"], "drive")
                self.assertEqual(plan["resource_assignments"]["uart.USART2"]["owner"], "runtime.freertos")
            spec["providers"] = {"device.uart": "runtime.freertos"}
            project.write_text(json.dumps(spec))
            with self.assertRaisesRegex(ValueError, "runtime.freertos does not provide device.uart"):
                resolve(project, ROOT, target="g474-freertos")
            spec["providers"] = {}
            spec["hardware"]["devices"]["drive"]["route"] = "link"
            project.write_text(json.dumps(spec))
            with self.assertRaisesRegex(ValueError, "uart.USART2: drive conflicts with runtime.freertos"):
                resolve(project, ROOT, target="g474-freertos")

    def test_external_product_resolves_new_instances_and_reports_negative(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp)/"consumer"
            shutil.copytree(EXAMPLE, path)
            project = path / "project.json"
            command = [sys.executable, str(ROOT/"xplat.py"), "resolve", "--project", str(project)]
            result = subprocess.run(command, cwd=temp, capture_output=True, text=True)
            self.assertEqual(result.returncode,0,result.stderr)
            ir = json.loads(result.stdout)
            self.assertIn("generated/xp_devices.c",ir["sources"])
            self.assertIn("stm32g4.uart",ir["modules"])
            self.assertEqual(ir["device_bindings"]["instances"]["drive"]["divisor"],278)
            data = read(project)
            data["hardware"]["claims"] = read(RESERVATIONS)
            data["hardware"]["claims"][1]["frequency_hz"] = 50
            project.write_text(json.dumps(data))
            result = subprocess.run(command,cwd=temp,capture_output=True,text=True)
            self.assertNotEqual(result.returncode,0)
            self.assertRegex(result.stderr,"TIM1.*control-pwm.*servo-stage")

    def test_compiler_tuple_rejects_a_board_of_another_architecture(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp) / "consumer"
            shutil.copytree(ROOT / "examples/composition", folder)
            project = read(folder / "project.json")
            project["hardware"] = {"board": "board.json"}
            board = read(ROOT / "platform/hardware/boards/linux-x86-64/contract-v1.json")
            board.update(id="nucleo-g474re", soc="@xplat/platform/hardware/socs/linux-x86-64.json")
            (folder / "board.json").write_text(json.dumps(board))
            for target in ("g474-bare", "g474-freertos"):
                with self.subTest(target=target):
                    project["target"] = target
                    (folder / "project.json").write_text(json.dumps(project))
                    result = subprocess.run([sys.executable, str(ROOT / "xplat.py"), "resolve"],
                                            cwd=folder, capture_output=True, text=True)
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn("architecture_id", result.stderr)

    def test_mmio_provider_rejected_for_other_soc_before_linking(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp) / "consumer"
            shutil.copytree(EXAMPLE, folder)
            project = read(folder / "project.json")
            project["target"] = "host"
            for key in ("hardware", "tests", "budget"):
                project.pop(key)
            module = read(folder / "app/component.json")
            module.pop("device_requires")
            module["requires"] = {"device.uart": 1}
            (folder / "app/component.json").write_text(json.dumps(module))
            (folder / "app/main.c").write_text("int main(void) { return 0; }\n")
            (folder / "project.json").write_text(json.dumps(project))
            result = subprocess.run([sys.executable, str(ROOT / "xplat.py"), "configure"],
                                    cwd=folder, capture_output=True, text=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("stm32g4.uart", result.stderr)
            self.assertIn("soc_id", result.stderr)
            self.assertIn("linux-x86-64", result.stderr)

    @unittest.skipUnless(shutil.which("arm-none-eabi-gcc"), "GNU Arm compiler is unavailable")
    def test_external_board_bytes_are_locked_before_rebuild(self):
        with tempfile.TemporaryDirectory() as temp:
            project = Path(temp) / "product"
            shutil.copytree(EXAMPLE, project)
            board = read(BOARD)
            board["part"] = "@xplat/platform/hardware/parts/stm32g474ret6.json"
            descriptor = project / "local-board.json"
            descriptor.write_text(json.dumps(board))
            path = project / "project.json"
            data = read(path)
            data["hardware"]["board"] = "local-board.json"
            path.write_text(json.dumps(data))
            cmd = [sys.executable, str(ROOT / "xplat.py")]
            cfg = ["--project", str(path)]
            subprocess.run([*cmd,"configure",*cfg], cwd=temp, capture_output=True, check=True)
            subprocess.run([*cmd,"build","--locked",*cfg], cwd=temp, capture_output=True, check=True)
            output = project / "build/g474-bare/current/app.elf"
            expected = output.read_bytes()
            descriptor.write_text(descriptor.read_text() + "\n")
            rejected = subprocess.run([*cmd,"build","--locked",*cfg],cwd=temp,capture_output=True,text=True)
            self.assertNotEqual(rejected.returncode, 0)
            self.assertIn("local-board.json",rejected.stderr)
            self.assertEqual(output.read_bytes(),expected)
