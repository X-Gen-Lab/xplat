"""Observe integer symbols in the CH32V203 RV32 CPU and memory model."""
from xplat_engine.verification.executors.renode_memory import linked_ram_address, observe
from xplat_engine.verification.fixture import model_access
from xplat_engine.verification.process import program_identity


def tool_identity(plan, env):
    return program_identity(env, "renode")


def execute(plan, image, platform_root, env):
    model_access(plan, ("ch32v203c8t6-flash-ref", "cpu-memory-v1"))
    test = plan["test"]
    model = "platform/platform/providers/bsp/ch32v203/model/cpu-memory.repl"
    if test.get("files") != {"model": model}:
        raise ValueError("expected the registered CH32 CPU/memory model")
    return observe(plan, image, env, model, "RV32IMAC CPU and memory")
