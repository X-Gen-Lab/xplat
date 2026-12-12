"""Observe G474 software at its actual image offset, using the registered board model."""
from xplat_engine.verification.executors.renode_memory import observe
from xplat_engine.verification.fixture import model_access
from xplat_engine.verification.process import program_identity


def tool_identity(plan, env):
    return program_identity(env, "renode")


def execute(plan, image, platform_root, env):
    model_access(plan, ("nucleo-g474re", "contract-v1"), clocks=(("cpu", 16000000),))
    model = "platform/platform/providers/bsp/stm32g474/model/nucleo-g474re.repl"
    if (plan["test"].get("files") != {"model": model} or "layout" not in plan["build"]
            or plan["abi"]["part_id"] != "stm32g474ret6"):
        raise ValueError("expected the registered G474 board and image")
    vector = plan["build"]["layout"]["origin"]
    report = observe(plan, image, env, model, "Cortex-M4F, reset HSI and RAM", vector=vector)
    return dict(report, vector_base=vector, model="renode-nucleo-g474re")
