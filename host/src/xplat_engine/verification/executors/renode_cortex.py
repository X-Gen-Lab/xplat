"""Observe Cortex software at the resolved image offset against a platform model."""
from xplat_engine.verification.executors.renode_memory import observe
from xplat_engine.verification.fixture import model_access
from xplat_engine.verification.process import program_identity


def tool_identity(plan, env):
    return program_identity(env, "renode")


def registered_model(plan, model_file):
    """Validate the same model identity for execution and offline debug export."""
    board = plan["board"]
    model_access(plan, (board, "contract-v1"))
    directory = "stm32g474" if board == "nucleo-g474re" else "cortex-m"
    model = f"platform/platform/providers/bsp/{directory}/model/{board}.repl"
    if (plan["test"].get("files") != {"model": model} or "layout" not in plan["build"]
            or not plan["build"].get("source_sdk")):
        raise ValueError("expected the registered Cortex board and image")
    hz = plan["hardware"]["clocks"]["cpu"]
    declaration = model_file.read_text().splitlines()
    if [s.strip() for s in declaration if "systickFrequency:" in s] != [f"systickFrequency: {hz}"]:
        raise ValueError("Cortex SysTick model and board clock disagree")
    return model


def execute(plan, image, platform_root, env):
    model = registered_model(plan, image.parent / plan["test"].get("files", {}).get("model", ""))
    board = plan["board"]
    vector = plan["build"]["layout"]["origin"]
    report = observe(plan, image, env, model, f"{board} reset clock, CPU and RAM", vector=vector)
    return dict(report, vector_base=vector, model="renode-" + board)
