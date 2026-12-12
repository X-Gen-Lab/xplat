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

    def test_legacy_s3_protects_uart0_and_usb(self):
        self.plan = self.load('esp32s3-idf')
        self.check()
        with self.assertRaisesRegex(ValueError, 'console.*UART0'):
            self.check(ESP_CONSOLE_UART_NUM=1)
