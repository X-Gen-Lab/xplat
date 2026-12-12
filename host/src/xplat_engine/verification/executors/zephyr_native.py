"""Execute a Zephyr native_sim application and observe its declared success line."""

from xplat_engine.verification.process import run_observer
from xplat_engine.model.manifest import ProjectError


def execute(plan, image, platform_root, env):
    marker = plan["test"].get("success_line")
    if not isinstance(marker, str) or not marker.strip() or "\n" in marker:
        raise ProjectError("Zephyr native_sim executor requires a success_line")
    result = run_observer([image / "app.elf"], cwd=image, env=env, capture_output=True,
                            text=True, timeout=30, check=True)
    if marker not in result.stdout.splitlines():
        raise ProjectError(f"Zephyr native_sim did not emit {marker!r}: {result.stdout[-300:]}")
    return {"level": "model", "model": "zephyr-native-sim", "exit_code": result.returncode, "observed": marker}
