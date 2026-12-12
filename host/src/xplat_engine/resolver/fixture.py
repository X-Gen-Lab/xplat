"""Apply model fixture permissions to resolved resource ownership."""
from xplat_engine.model.hardware import require


def permissions(fixture, assignments, modules):
    shared = {}
    for resource, mode in sorted(fixture['shared'].items()):
        entry = assignments.get(resource, {})
        require(entry and not entry.get('policy') and entry.get('owner') != fixture['id']
                and fixture['id'] not in entry.get('owners', []),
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
