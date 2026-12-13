"""Exercise native board ownership through resolution and the SDK's post-configure checks."""
import json
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

from xplat_engine.backends.native import zephyr
from xplat_engine.backends.native.input_audit import configured_units
from xplat_engine.model.native_sdk import RELEASES
from xplat_engine.resolver import resolve


ROOT = Path(__file__).resolve().parents[2]
SAMPLE = ROOT / "examples/native/zephyr-stm32"
SDK = "zephyr-stm32@4.2.0"


class ZephyrBoardTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name)
        self.project = self.work / "project.json"
        shutil.copytree(SAMPLE, self.work, dirs_exist_ok=True)
        self.plan, _ = resolve(self.project, ROOT)

    def test_external_project_consumes_link_and_pins_the_module_graph(self):
        self.assertEqual(self.plan["abi"]["part_id"], "stm32g474ret6")
        self.assertIn("link.codec", self.plan["module_graph"]["product.zephyr-stm32"])
        self.assertIn("platform/platform/dependencies/sdk/releases.json", self.plan["inputs"])
        self.assertEqual(self.plan["test"]["executor"], None)
        self.assertFalse(self.plan["generated"])
        self.assertEqual(set(RELEASES[SDK]["components"]), {"cmsis_6", "hal_stm32"})

    def test_native_owner_rejects_extra_claims_and_simulator_execution(self):
        data = json.loads(self.project.read_bytes())
        for resource in ("gpio.PA2", "gpio.PA5", "irq.PENDSV"):
            data["hardware"] = {"claims": [{"owner": "other", "resource": resource}]}
            self.project.write_text(json.dumps(data))
            with self.assertRaisesRegex(ValueError, "conflicts|Zephyr owns"):
                resolve(self.project, ROOT)
        del data["hardware"]
        data["tests"] = {"g474-zephyr": {"executor": "zephyr-native"}}
        self.project.write_text(json.dumps(data))
        with self.assertRaisesRegex(ValueError, "cannot execute"):
            resolve(self.project, ROOT)

    def test_native_metadata_and_abi_refuse_drift(self):
        info = RELEASES[SDK]["boards"]["nucleo_g474re"]
        tools = {"zephyr_board": info, "zephyr_modules": self.work}
        folder = self.work / "zephyr"
        folder.mkdir()
        good = ('CONFIG_BOARD="nucleo_g474re"\nCONFIG_SOC="stm32g474xx"\nCONFIG_ARM=y\n'
                'CONFIG_SYS_CLOCK_HW_CYCLES_PER_SEC=170000000\n')
        conf = folder / ".config"
        dts = folder / "zephyr.dts"
        dts.write_text('compatible = "st,stm32g474re-nucleo";')
        with patch.object(zephyr, "source_identity"):
            conf.write_text(good)
            zephyr.check_board(self.plan, self.work, tools)
            for bad in (good.replace("474", "431"), good.replace("170000000", "170000001"), good + "CONFIG_FPU=y\n"):
                conf.write_text(bad)
                with self.assertRaisesRegex(ValueError, "Kconfig|clock"):
                    zephyr.check_board(self.plan, self.work, tools)
            conf.write_text(good)
            dts.write_text('compatible = "other";')
            with self.assertRaisesRegex(ValueError, "Devicetree"):
                zephyr.check_board(self.plan, self.work, tools)

    def test_compiler_rejects_conflicting_device_or_abi(self):
        config = RELEASES[SDK]["boards"]["nucleo_g474re"]
        source = self.work / "project/main.c"
        compiler = self.work / "arm-none-eabi-gcc"
        build = self.work / "native-build"
        build.mkdir()
        tools = {"cc": compiler, "sdk": self.work / "sdk", "zephyr_board": config}
        flags = ["-mcpu=cortex-m4", "-mthumb", "-DSTM32G474xx", "-mabi=aapcs"]
        for extra in ([], ["-mfloat-abi=hard"], ["-mcpu=cortex-m0plus"]):
            row = dict(directory=str(build), file=str(source), output="main.o",
                       arguments=[str(compiler), *flags, *extra])
            (build / "compile_commands.json").write_text(json.dumps([row]))
            if extra:
                with self.assertRaisesRegex(ValueError, "CPU"):
                    configured_units({"sources": ["project/main.c"]}, self.work, tools, build)
            else:
                configured_units({"sources": ["project/main.c"]}, self.work, tools, build)
