"""Launch executors, identify runner tools and propagate process failures."""
from contextlib import ExitStack, contextmanager, suppress
import os
from pathlib import Path
import select
import shutil
import signal
import subprocess
from threading import current_thread, main_thread
import time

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


class ExecutionInterrupted(KeyboardInterrupt):
    def __init__(self, signum):
        self.signum = signum
        super().__init__(f"execution interrupted by {signal.Signals(signum).name}")


class _ObserverProcess(subprocess.Popen):
    def kill_group(self):
        if self.returncode is None:
            with suppress(ProcessLookupError):
                os.killpg(self.pid, signal.SIGKILL)

    def wait(self, timeout=None):
        if self.returncode is not None:
            return self.returncode
        # Keep the process group leader's PID reserved until all owned processes
        # have received their cleanup signal.
        flags = os.WEXITED | os.WNOWAIT
        if timeout is None:
            os.waitid(os.P_PID, self.pid, flags)
        else:
            deadline = time.monotonic() + timeout
            while os.waitid(os.P_PID, self.pid, flags | os.WNOHANG) is None:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise subprocess.TimeoutExpired(self.args, timeout)
                time.sleep(min(0.01, remaining))
        self.kill_group()
        return super().wait()


@contextmanager
def _observer_signals(handler):
    with ExitStack() as restore:
        if current_thread() is main_thread():
            defaults = {signal.SIGINT: signal.default_int_handler, signal.SIGTERM: signal.SIG_DFL}
            for signum, default in defaults.items():
                previous = signal.getsignal(signum)
                if previous == default:
                    signal.signal(signum, handler)
                    restore.callback(signal.signal, signum, previous)
        yield


@contextmanager
def test_process(command, **options):
    """Clean up the observer's process group when a test fails or is interrupted."""
    pending = None
    can_interrupt = False

    def interrupt(signum, _frame):
        nonlocal pending, can_interrupt
        if pending is None:
            pending = ExecutionInterrupted(signum)
        # Record cancellation during Popen until the child can be reaped.
        if can_interrupt:
            can_interrupt = False
            raise pending

    with _observer_signals(interrupt), _ObserverProcess(command, start_new_session=True, **options) as child:
        try:
            can_interrupt = True
            if pending is not None:
                raise pending
            yield child
        except BaseException:
            can_interrupt = False
            child.kill_group()
            raise
        finally:
            can_interrupt = False
    if pending is not None:
        raise pending


def run_observer(command, *, input=None, capture_output=False, timeout=None, check=False, **options):
    """Run an observer with the same cancellation and timeout rules as a piped test."""
    if input is not None:
        if options.get("stdin") is not None:
            raise ValueError("stdin and input cannot be used together")
        options["stdin"] = subprocess.PIPE
    if capture_output:
        if options.get("stdout") is not None or options.get("stderr") is not None:
            raise ValueError("stdout and stderr cannot be set with capture_output")
        options.update(stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    with test_process(command, **options) as child:
        stdout, stderr = child.communicate(input, timeout=timeout)
        result = subprocess.CompletedProcess(child.args, child.returncode, stdout, stderr)
        if check:
            result.check_returncode()
        return result


def observer_output(command, **options):
    return run_observer(command, stdout=subprocess.PIPE, check=True, **options).stdout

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
