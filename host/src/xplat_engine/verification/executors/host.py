"""Execute a native Host test application and record its exit status."""
from xplat_engine.verification.process import test_process, wait_for_exit


def execute(plan, image, platform_root, env):
    timeout = plan["test"].get("timeout_seconds", 30)
    if type(timeout) is not int or not 1 <= timeout <= 3600:
        raise ValueError("host timeout_seconds must be an integer from 1 through 3600")
    with test_process([image / "app.elf"], cwd=image.parent, env=env) as child:
        status = wait_for_exit(child, timeout)
    return {"level": "host", "exit_code": status, "observed": {"kind": "process-exit"}}
