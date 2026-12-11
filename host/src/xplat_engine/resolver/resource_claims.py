"""Exclusive resources and shared timer bases, scoped to a board instance."""
from xplat_engine.model.hardware import require


def reserve(node, name, owner, frequency, allocations, timer_bases):
    existing = allocations.get(name)
    if existing:
        raise ValueError(f"{node} {name}: {existing['owner']} conflicts with {owner}")
    pieces = name.split(".")
    record = {"owner": owner}
    if pieces[0] == "timer" and len(pieces) == 3:
        require(type(frequency) is int and frequency > 0, f"{node} {name}: expected positive frequency_hz")
        timer = ".".join(pieces[:2])
        if timer in allocations:
            raise ValueError(f"{node} {timer}: {allocations[timer]['owner']} conflicts with {owner}")
        if timer in timer_bases:
            hz, first = timer_bases[timer]
            require(hz == frequency, f"{node} {timer}: {first} needs {hz} Hz, {owner} needs {frequency} Hz")
        else:
            timer_bases[timer] = frequency, owner
        record["frequency_hz"] = frequency
    else:
        require(frequency is None, f"{node} {name}: frequency_hz only applies to timer channels")
        if name in timer_bases:
            raise ValueError(f"{node} {name}: {timer_bases[name][1]} conflicts with {owner}")
    allocations[name] = record
