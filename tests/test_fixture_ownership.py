"""Exercise resource ownership from out-of-tree products and model fixture declarations."""
import json
from pathlib import Path
import shutil
import tempfile
import unittest

from xplat_engine.verification.executors import renode_rv32, stream_vectors, ucsim
from xplat_engine.resolver import resolve

ROOT = Path(__file__).resolve().parents[1]


class OwnershipTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.project = Path(temp.name) / 'consumer'

    def example(self, name):
        shutil.copytree(ROOT / 'examples' / name, self.project)
        return json.loads((self.project / 'project.json').read_text())

    def solve(self, spec, target=None):
        path = self.project / 'project.json'
        path.write_text(json.dumps(spec))
        return resolve(path, ROOT, target=target)[0]

    def test_model_uart_needs_existing_endpoint_and_explicit_peer_access(self):
        spec = self.example('composition')
        spec['profile'] = 'standard'
        test = {'executor': 'stream-vectors', 'runner': 'renode', 'files': {
            'board': '@xplat/platform/providers/bsp/stm32g474/model/nucleo-g474re.repl', 'vectors': 'quiet.json'}}
        spec['tests'] = {'g474-bare': test}
        (self.project / 'quiet.json').write_text('{"schema":1,"steps":[{"input":"01","wait_ms":10,"output":""}]}')
        plan = self.solve(spec, 'g474-bare')
        with self.assertRaisesRegex(ValueError, 'declare model fixture'):
            stream_vectors.execute(plan, self.project, ROOT, {})
        test['fixture'] = {'scope': 'model', 'shared': {'uart.USART2': 'uart-peer'}}
        with self.assertRaisesRegex(ValueError, 'uart.USART2 requires a product owner'):
            self.solve(spec, 'g474-bare')
        spec['hardware'] = {'claims': [{'owner': 'consumer', 'resource': 'uart.USART2'}]}
        test['fixture']['shared']['uart.USART2'] = 'observe'
        plan = self.solve(spec, 'g474-bare')
        with self.assertRaisesRegex(ValueError, 'missing uart-peer permission'):
            stream_vectors.execute(plan, self.project, ROOT, {})

    def test_fixture_owns_free_pin_and_cannot_reserve_product_pin(self):
        spec = self.example('hardware/dual-uart')
        f = spec['tests']['g474-bare']['fixture']
        f['claims'] = [{'resource':'gpio.PA5'}]
        plan = self.solve(spec)
        self.assertEqual(plan['verification']['owns'], ['gpio.PA5'])
        self.assertEqual(plan['resource_assignments']['gpio.PA5']['owner'], 'fixture.dual-uart-renode')
        self.assertEqual(plan['verification']['shared']['uart.USART2'], {'owner':'console', 'access':'observe'})
        f['claims'][0]['resource'] = 'gpio.PA2'
        with self.assertRaisesRegex(ValueError, 'console conflicts with fixture'):
            self.solve(spec)
        f['claims'][0]['resource'] = 'gpio.PA5'
        f['shared']['gpio.PA5'] = 'observe'
        with self.assertRaisesRegex(ValueError, 'requires a product owner'):
            self.solve(spec)

    def test_irqs_follow_handlers_and_weak_uart_fallback(self):
        spec = self.example('communication')
        expected = {'avr': ('irq.TIMER0_COMPA', 'runtime.avr'), 'g474-freertos': ('irq.USART2', 'runtime.freertos')}
        for target, (irq, owner) in expected.items():
            spec.pop('hardware', None)
            self.assertEqual(self.solve(spec, target)['resource_assignments'][irq]['owner'], owner)
            spec['hardware'] = {'claims':[{'owner':'other', 'resource':irq}]}
            with self.assertRaisesRegex(ValueError, irq + ': ' + owner + ' conflicts with other'):
                self.solve(spec, target)
        spec.pop('hardware')
        irqs = self.solve(spec, 'g474-freertos')['resource_assignments']
        for irq in ('irq.SVCALL', 'irq.PENDSV', 'irq.SYSTICK'):
            self.assertEqual(irqs[irq]['owner'], 'target.g474-freertos')

    def test_native_boot_console_and_gateway_cannot_be_reallocated(self):
        spec = self.example('native/esp32s3')
        plan = self.solve(spec)
        link = plan['hardware']['board']['routes']['link']
        self.assertEqual(link['function'], 2)
        uart1 = plan['hardware']['soc']['peripherals']['uart.UART1']
        self.assertEqual(uart1['pinmux'], {'tx': {'gpio.GPIO17': [2]}, 'rx': {'gpio.GPIO18': [2]}})
        self.assertEqual(plan['verification']['shared']['uart.UART1'], {'owner':'product.gateway','access':'uart-peer'})
        self.assertEqual(plan['verification']['shared']['uart.UART0'], {'owner':'target.esp32s3-idf','access':'observe'})
        for resource in ['gpio.GPIO17','gpio.GPIO18','gpio.GPIO43','gpio.GPIO44','irq.UART1','uart.UART0','uart.UART1']:
            with self.subTest(resource=resource):
                spec['hardware'] = {'claims':[{'owner':'other','resource':resource}]}
                with self.assertRaisesRegex(ValueError, resource + '.*conflicts with other'):
                    self.solve(spec)

    def test_fixture_cannot_grant_itself_another_module_output_or_excess_bytes(self):
        spec = self.example('8051')
        f = spec['tests']['at89s52']['fixture']
        f['write_buffers'] = {'xp_test_status': 1}
        with self.assertRaisesRegex(ValueError, 'xp_test_status needs one reachable firmware fixture input owner'):
            self.solve(spec)
        f['write_buffers'] = {'xp_packet': 20}
        with self.assertRaisesRegex(ValueError, 'exceeds the example.rom.check fixture input'):
            self.solve(spec)
        f['write_buffers'] = {'xp_packet': 19}
        self.assertEqual(self.solve(spec)['verification']['write_buffers']['xp_packet']['owner'], 'example.rom.check')

    def test_xdata_input_cannot_double_as_observation(self):
        link_map = ('C:   00000010  _halt   app\nC:   00000007  _ready   app\n'
                    'XSEG 00000000 00000010 = 16. bytes\nD:   00000002  _reading  app\n')
        case = {'id': 'ordinary', 'write': {'symbol':'input','bytes':[1]},
                'expect':[{'symbol':'reading','space':'xdata','value':0}]}
        cfg = {'stop':'halt','ready':'ready'}
        with self.assertRaisesRegex(ValueError, 'observations cannot alias'):
            ucsim.case_commands(case, cfg, link_map, {'input':(1, 4)})
        case['write']['bytes'] = [1, 2, 3, 4]
        with self.assertRaisesRegex(ValueError, '3-byte fixture grant'):
            ucsim.case_commands(case, cfg, link_map, {'input':(1,4)})

    def test_rv32_reads_only_within_actual_data_object(self):
        plan = {'hardware':{'memory':{'ram':{'usage':'sram','origin':0x1000,'size':16}}}}
        table = ' .sbss.ready\n                0x1004        0x1 obj/2.o\n                0x1004       ready\n'
        self.assertEqual(renode_rv32.linked_ram_address(plan,table,'ready',8),0x1004)
        with self.assertRaisesRegex(ValueError,'exceeds the linked RAM object'):
            renode_rv32.linked_ram_address(plan,table,'ready',16)
        with self.assertRaisesRegex(ValueError,'unique linked C data object'):
            renode_rv32.linked_ram_address(plan,table,'missing',8)
        plan['hardware']['memory']['ram']['size'] = 4
        with self.assertRaisesRegex(ValueError,'exceeds the linked RAM object'):
            renode_rv32.linked_ram_address(plan,table,'ready',8)
