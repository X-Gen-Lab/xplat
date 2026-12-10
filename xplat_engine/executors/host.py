"""Execute a native Host test application and record its exit status."""
import subprocess


def execute(plan, image, platform_root, env):
    result = subprocess.run([image / "app.elf"], cwd=image.parent, env=env, check=True)
    return {"level": "host", "exit_code": result.returncode}
