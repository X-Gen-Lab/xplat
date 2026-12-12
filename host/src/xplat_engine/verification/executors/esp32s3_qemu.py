"""ESP32-S3 contract-v1 UART peer fixture for the reference link-v1 gateway."""
from xplat_engine.infrastructure.files import require
from xplat_engine.verification.executors.esp_qemu import model_identity, run_model
from xplat_engine.verification.fixture import model_access


def tool_identity(plan, env):
    return model_identity("esp32s3", env)


def execute(plan, image, platform_root, env):
    model_access(plan, ("esp32-s3-devkitc-1", "contract-v1"), peer=("uart.UART1",), observe=("uart.UART0",))
    require(set(plan["test"].get("files", {})) == {"probe", "vectors"},
            "ESP32-S3 executor requires the shipped UART probe and link vectors")
    return run_model(plan, image, env, "esp32s3", None)
