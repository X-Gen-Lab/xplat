"""Execute a native Host test application and record its exit status."""
import os
import signal
import subprocess


def execute(plan, image, platform_root, env):
    timeout = plan["test"].get("timeout_seconds", 30)
    if type(timeout) is not int or not 1 <= timeout <= 3600:
        raise ValueError("host timeout_seconds must be an integer from 1 through 3600")
    command = [image / "app.elf"]
    with subprocess.Popen(command, cwd=image.parent, env=env, start_new_session=True) as child:
        try:
            status = child.wait(timeout=timeout)
        except (subprocess.TimeoutExpired, KeyboardInterrupt):
            try:
                os.killpg(child.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            raise
    if status:
        raise subprocess.CalledProcessError(status, command)
    return {"level": "host", "exit_code": status}
