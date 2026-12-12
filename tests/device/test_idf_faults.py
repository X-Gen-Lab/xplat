"""Compile the real provider sources against controlled failure injection points.

Only the SDK boundary is doubled here. Official targets and QEMU are separate
checks. The temporary include directory is never visible to product builds.
"""
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
PROVIDERS = ROOT / "platform/providers/native/esp-idf"
DOUBLES = Path(__file__).with_name("idf_faults")


class IDFProviderFaults(unittest.TestCase):
    def exercise(self, provider, source, headers):
        with tempfile.TemporaryDirectory() as folder:
            work = Path(folder)
            name = provider.replace("-", "_")
            for header in ("esp_err.h", *headers):
                path = work / header
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(f'#include "{name}_double.h"\n', encoding="ascii")
            include = [work, DOUBLES, PROVIDERS / provider / "include", PROVIDERS / provider / "src",
                       *(ROOT / "platform/contracts" / name for name in ("core", "execution", "time", "io"))]
            exe = work / provider
            command = ["cc", "-std=c99", "-Wall", "-Wextra", "-Werror",
                       *[f"-I{path}" for path in include], str(PROVIDERS / provider / "src" / source),
                       str(DOUBLES / f"{name}.c"), "-o", str(exe)]
            subprocess.run(command, check=True, cwd=work, timeout=30)
            result = subprocess.run([exe], cwd=work, text=True, capture_output=True, timeout=10)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_smp_publication_quiescence_and_reuse(self):
        self.exercise("runtime", "execution.c", ["esp_timer.h", "freertos/FreeRTOS.h", "freertos/task.h"])

    def test_native_flash_abort_and_rollback_failures(self):
        self.exercise("ota", "ota.c", ["esp_ota_ops.h", "sdkconfig.h", "mbedtls/sha256.h"])

    def test_partial_driver_start_timeout_and_release_retry(self):
        self.exercise("io", "io.c", ["driver/gpio.h", "driver/i2c_master.h", "driver/ledc.h",
                                     "driver/spi_master.h", "driver/uart.h", "freertos/FreeRTOS.h", "soc/soc_caps.h"])

    def test_p4_partial_start_usb_timeout_and_stop_failure(self):
        self.exercise("p4-av", "station.c", ["driver/i2s_std.h", "driver/sdmmc_host.h", "esp_intr_alloc.h",
                                             "esp_timer.h", "freertos/FreeRTOS.h", "sd_pwr_ctrl_by_on_chip_ldo.h",
                                             "sdmmc_cmd.h", "usb/usb_host.h"])
