"""Validate a model-only fixture declaration before allocating its resources."""
import re

from xplat_engine.model.hardware import fields, integer, obj, require


def declaration(test):
    if 'fixture' not in test:
        return None
    fixture = test['fixture']
    fields(fixture, ('scope',), ('shared', 'claims', 'write_buffers'), 'test fixture')
    require(test['executor'] and fixture['scope'] == 'model', 'fixture requires a named model executor')
    identifier = 'fixture.' + test['executor']
    claims = fixture.get('claims', [])
    require(isinstance(claims, list), f'{identifier}: expected fixture claims list')
    for claim in claims:
        fields(claim, ('resource',), ('frequency_hz', 'requires', 'source', 'request'), identifier)
    buffers = obj(fixture.get('write_buffers', {}), identifier + ' write_buffers')
    for symbol, size in buffers.items():
        require(isinstance(symbol, str) and re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*', symbol),
                f'{identifier}: invalid fixture buffer {symbol!r}')
        integer(size, 1, 65536, identifier + ' buffer ' + symbol)
    shared = obj(fixture.get('shared', {}), identifier + ' shared')
    for key, mode in shared.items():
        require(isinstance(key, str) and (mode == 'observe' or mode == 'uart-peer' and key.startswith('uart.')),
                f'{identifier}: unsupported fixture access {mode!r} for {key}')
    return {'id': identifier, 'scope': 'model', 'claims': claims, 'shared': shared, 'write_buffers': buffers}
