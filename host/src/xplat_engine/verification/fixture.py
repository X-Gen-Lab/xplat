"""Check the frozen model resource permissions before execution."""
from xplat_engine.model.hardware import require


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
