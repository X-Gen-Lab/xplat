"""Resolve model-only fixture permissions alongside production resource ownership."""
import re

from .hardware import fields, integer, obj, require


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


def permissions(fixture, assignments, modules):
    shared = {}
    for resource, mode in sorted(fixture['shared'].items()):
        entry = assignments.get(resource, {})
        require(entry and entry.get('owner') != fixture['id'] and fixture['id'] not in entry.get('owners', []),
                f"{fixture['id']}: shared {resource} requires a product owner")
        shared[resource] = {'access': mode, **entry}
    buffers = {}
    for symbol, size in sorted(fixture['write_buffers'].items()):
        offering = [(owner, module['fixture_inputs'][symbol]) for owner, module in modules.items()
                    if symbol in module.get('fixture_inputs', {})]
        require(len(offering) == 1, f"{fixture['id']}: {symbol} needs one reachable firmware fixture input owner")
        owner, spec = offering[0]
        require(size <= spec['bytes'], f"{fixture['id']}: {symbol} exceeds the {owner} fixture input")
        buffers[symbol] = {'space': spec['space'], 'bytes': size, 'owner': owner}
    return {'id': fixture['id'], 'scope': fixture['scope'], 'shared': shared,
            'owns': sorted(claim['resource'] for claim in fixture['claims']), 'write_buffers': buffers}


def model_access(plan, board=None, *, peer=(), observe=(), clocks=()):
    """A shipped observer must match its frozen resources before starting the model."""
    access = plan.get('verification', {})
    expected = 'fixture.' + plan['test']['executor']
    require(access.get('id') == expected and access.get('scope') == 'model',
            f'{expected}: declare model fixture permissions before starting the runner')
    if board:
        require((plan.get('board'), plan.get('revision')) == board,
                f'{expected}: model requires board {board[0]}@{board[1]}')
    for clock, hz in clocks:
        require(plan['hardware']['clocks'].get(clock) == hz, f'{expected}: model needs {clock} at {hz} Hz')
    for resource, mode in [*((r, 'uart-peer') for r in peer), *((r, 'observe') for r in observe)]:
        require(access['shared'].get(resource, {}).get('access') == mode or
                mode == 'observe' and resource in access['owns'],
                f'{expected}: missing {mode} permission for {resource}')
    return access
