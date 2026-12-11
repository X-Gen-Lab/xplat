"""Launch executors, identify runner tools and propagate process failures."""
from contextlib import contextmanager, suppress
import os
from pathlib import Path
import select
import shutil
import signal
import subprocess

from xplat_engine.infrastructure.files import file_hash


def model_program(env, *names):
    for name in names:
        selected = shutil.which(name, path=env["PATH"])
        if selected:
            return Path(selected).absolute()
    return None

def program_identity(env, *names):
    selected = model_program(env, *names)
    return {"command": selected.name, "sha256": file_hash(selected)} if selected else {"available": False}

@contextmanager
def test_process(command, **options):
    """Clean up the launched process group when a host test fails or is interrupted."""
    with subprocess.Popen(command, start_new_session=True, **options) as child:
        try:
            yield child
        except BaseException:
            with suppress(ProcessLookupError):
                os.killpg(child.pid, signal.SIGKILL)
            raise

def wait_for_exit(child, timeout=5, *, observe_eof=False):
    if observe_eof:
        if not select.select([child.stdout], [], [], timeout)[0]:
            raise subprocess.TimeoutExpired(child.args, timeout)
        if os.read(child.stdout.fileno(), 1):
            raise ValueError("unexpected trailing application output")
    status = child.wait(timeout=timeout)
    if status:
        raise subprocess.CalledProcessError(status, child.args)
    return status
