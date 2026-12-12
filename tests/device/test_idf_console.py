"""Cross-check SDK effective choices against physical routes, including inherited settings."""
from pathlib import Path
import tempfile
import unittest

from xplat_engine.backends.native.configuration import check_idf_config
from xplat_engine.resolver import resolve

ROOT = Path(__file__).resolve().parents[2]


class ConsoleTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.stage = Path(folder.name)
        (self.stage / 'native-project').mkdir()
        self.plan = self.load('esp32s3-idf55')

    def load(self, target):
        example = 'native/esp32s3' if target == 'esp32s3-idf' else 'getting-started'
        plan = resolve(ROOT / 'examples' / example / 'project.json', ROOT, target=target)[0]
        plan['esp_idf']['layers'] = []  # No explicit Kconfig opinions from the product.
        return plan

    def check(self, **settings):
        options = dict(ESP_CONSOLE_UART='y', ESP_CONSOLE_UART_DEFAULT='y',
                       ESP_CONSOLE_UART_NUM=0, ESP_CONSOLE_SECONDARY_USB_SERIAL_JTAG='y')
        storage = self.plan['hardware'].get('storage')
        if storage:
            options['ESPTOOLPY_FLASHSIZE'] = f'"{storage["flash_bytes"] // 1048576}MB"'
        options.update(settings)
        (self.stage / 'native-project/sdkconfig').write_text(
            ''.join(f'CONFIG_{name}={value}\n' for name, value in options.items()))
        return check_idf_config(self.plan, self.stage, [])

    def test_default_and_equivalent_custom_console(self):
        self.check()
        for tx, rx in ((43, 44), (-1, -1)):
            self.check(ESP_CONSOLE_UART_DEFAULT='n', ESP_CONSOLE_UART_CUSTOM='y',
                       ESP_CONSOLE_UART_TX_GPIO=tx, ESP_CONSOLE_UART_RX_GPIO=rx)

    def test_sdk_console_cannot_silently_take_another_uart_or_pin(self):
        for options in [dict(ESP_CONSOLE_UART_NUM=1), dict(ESP_CONSOLE_UART_TX_GPIO=17),
                        dict(ESP_CONSOLE_UART_RX_GPIO=18)]:
            with self.subTest(options=options), self.assertRaisesRegex(ValueError, 'console.*UART0'):
                self.check(**dict(dict(ESP_CONSOLE_UART_DEFAULT='n', ESP_CONSOLE_UART_CUSTOM='y',
                                       ESP_CONSOLE_UART_TX_GPIO=43, ESP_CONSOLE_UART_RX_GPIO=44), **options))

    def test_usb_primary_or_no_console_does_not_match_the_board(self):
        for option in ('ESP_CONSOLE_NONE', 'ESP_CONSOLE_USB_CDC', 'ESP_CONSOLE_USB_SERIAL_JTAG'):
            with self.subTest(option=option), self.assertRaisesRegex(ValueError, 'console.*UART0'):
                self.check(ESP_CONSOLE_UART='n', ESP_CONSOLE_UART_DEFAULT='n',
                           ESP_CONSOLE_UART_NUM=-1, **{option: 'y'})

    def test_usb_secondary_cannot_steal_an_unreserved_pad(self):
        self.plan['hardware']['reserved'].pop('gpio.GPIO19')
        with self.assertRaisesRegex(ValueError, 'USB.*GPIO19'):
            self.check()
        self.check(ESP_CONSOLE_SECONDARY_USB_SERIAL_JTAG='n')

    def test_usb_secondary_cannot_borrow_another_device_reservation(self):
        # A reserved pad is not necessarily dedicated to USB.
        hardware = self.plan["hardware"]
        hardware["reserved"]["gpio.GPIO19"] = ["board.esp32-s3-devkitc-1.led"]
        with self.assertRaisesRegex(ValueError, "USB.*GPIO19.*led"):
            self.check()
        self.check(ESP_CONSOLE_SECONDARY_USB_SERIAL_JTAG="n")

    def test_custom_uart_pins_do_not_need_a_uart0_on_the_package(self):
        soc = self.plan["hardware"]["soc"]
        self.plan["hardware"]["board"]["console"] = "uart1"
        del soc["peripherals"]["uart.UART0"]
        options = dict(ESP_CONSOLE_UART_NUM=1, ESP_CONSOLE_UART_DEFAULT="n", ESP_CONSOLE_UART_CUSTOM="y")
        self.check(**options, ESP_CONSOLE_UART_TX_GPIO=17, ESP_CONSOLE_UART_RX_GPIO=18)
        with self.assertRaisesRegex(ValueError, "console.*UART1.*GPIO17"):
            self.check(**options, ESP_CONSOLE_UART_TX_GPIO=-1, ESP_CONSOLE_UART_RX_GPIO=-1)

    def test_psram_must_use_the_module_bus_even_when_auto_detecting_density(self):
        for chip, mode in [("esp32s3-idf55", "OCT"), ("esp32s2-idf", "QUAD"),
                           ("esp32c5-idf", "QUAD"), ("esp32p4-idf", "HEX")]:
            with self.subTest(chip=chip):
                self.plan = self.load(chip)
                options = dict(SPIRAM="y", SPIRAM_TYPE_AUTO="y", ESP_CONSOLE_SECONDARY_USB_SERIAL_JTAG="n")
                self.check(**options, **{"SPIRAM_MODE_" + mode: "y"})
                wrong = "OCT" if mode == "QUAD" else "QUAD"
                for mismatch in ({}, {"SPIRAM_MODE_" + wrong: "y"}):
                    with self.assertRaisesRegex(ValueError, "PSRAM.*SPIRAM_MODE_" + mode):
                        self.check(**options, **mismatch)

    def test_density_and_bus_constraints_are_independent(self):
        with self.assertRaisesRegex(ValueError, "density"):
            self.check(SPIRAM="y", SPIRAM_MODE_OCT="y", SPIRAM_TYPE_ESPPSRAM16="y")
        self.plan = self.load('esp32c3-idf')
        with self.assertRaisesRegex(ValueError, "without PSRAM"):
            self.check(SPIRAM="y", SPIRAM_MODE_QUAD="y")

    def test_fixed_crystal_matches_the_board_and_auto_detection_is_explicit(self):
        self.check(XTAL_FREQ=40)
        with self.assertRaisesRegex(ValueError, "XTAL_FREQ.*40000000"):
            self.check(XTAL_FREQ=26)
        self.plan = self.load("esp32c5-idf")
        self.check(XTAL_FREQ=0, XTAL_FREQ_AUTO="y")
        with self.assertRaisesRegex(ValueError, "XTAL_FREQ.*48000000"):
            self.check(XTAL_FREQ=0)

    def test_non_integral_flash_mib_must_not_round_down(self):
        self.plan["hardware"]["storage"]["flash_bytes"] += 1
        with self.assertRaisesRegex(ValueError, "flash size"):
            self.check()

    def test_legacy_s3_protects_uart0_and_usb(self):
        self.plan = self.load('esp32s3-idf')
        self.check()
        with self.assertRaisesRegex(ValueError, 'console.*UART0'):
            self.check(ESP_CONSOLE_UART_NUM=1)
