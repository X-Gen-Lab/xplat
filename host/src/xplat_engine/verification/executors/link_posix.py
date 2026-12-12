"""Exercise link-v1 using real nonblocking pipes, poll and CLOCK_MONOTONIC."""
import array
import fcntl
import hashlib
import json
import os
import select
import subprocess
import termios
import time

from xplat_engine.verification.process import test_process, wait_for_exit
from xplat_engine.verification.executors.probes import probe_file


def _receive(pipe, count):
    result = bytearray()
    deadline = time.monotonic() + 5
    while len(result) < count:
        remaining = deadline - time.monotonic()
        if remaining <= 0 or not select.select([pipe], [], [], remaining)[0]:
            raise ValueError("timeout waiting for link response")
        data = os.read(pipe.fileno(), count - len(result))
        if not data:
            raise ValueError("link closed before completing response")
        result.extend(data)
    return bytes(result)


def _wait_for_read(pipe):
    # Synchronize the stale-prefix test with consumption of the prefix.
    deadline = time.monotonic() + 5
    queued = array.array("i", [0])
    while True:
        fcntl.ioctl(pipe, termios.FIONREAD, queued, True)
        if queued[0] == 0:
            return
        if time.monotonic() >= deadline:
            raise ValueError("application did not consume the prefix")
        time.sleep(0.001)


def execute(plan, image, platform_root, env):
    vectors = probe_file(plan, image, "vectors", "tests/vectors/link-v1.json").read_bytes()
    cases = json.loads(vectors)["vectors"]
    observations = []
    with test_process([image / "app.elf"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                      cwd=image.parent, env=env, bufsize=0) as child:
        for item in cases:
            wire = bytes.fromhex(item["wire"])
            child.stdin.write(wire)
            if item["payload"] is None:
                _wait_for_read(child.stdin)
                if select.select([child.stdout], [], [], 0.035)[0]:
                    raise ValueError(f"{item['id']}: unexpected response to a corrupt frame")
                received = b""
            else:
                received = _receive(child.stdout, len(wire))
                if wire != received:
                    raise ValueError(f"{item['id']}: response {received.hex()}")
            observations.append({"case": item["id"], "echo": received.hex()})
        frame = bytes.fromhex(next(v["wire"] for v in cases if v["id"] == "abc"))
        child.stdin.write(frame[:2])
        _wait_for_read(child.stdin)
        time.sleep(0.150)
        child.stdin.write(frame[2:] + frame)
        child.stdin.close()
        if _receive(child.stdout, len(frame)) != frame:
            raise ValueError("timeout recovery produced the wrong frame")
        status = wait_for_exit(child, observe_eof=True)
        observations.extend(({"case": "stale-prefix", "echo": ""}, {"case": "after-timeout", "echo": frame.hex()}))
    for obs in observations:
        print(f"PASS {obs['case']} echo=[{obs['echo']}]")
    return {"passed": True, "level": "host", "model": "linux-posix", "exit_code": status,
            "vectors_sha256": hashlib.sha256(vectors).hexdigest(), "observations": observations}
