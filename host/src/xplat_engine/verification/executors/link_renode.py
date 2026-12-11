"""Observe link-v1 on the G474 USART2 with the static FreeRTOS task running."""
import os
import subprocess
import sys

from xplat_engine.verification.process import program_identity
from xplat_engine.verification.executors.probes import probe_file


from xplat_engine.verification.fixture import model_access

def tool_identity(plan, env):
    return program_identity(env, os.environ.get("RENODE", "renode"))


def execute(plan, image, platform_root, env):
    model_access(plan, ("nucleo-g474re", "contract-v1"), peer=("uart.USART2",), observe=("gpio.PA5",),
                 clocks=(("cpu", 16000000), ("apb1", 16000000)))
    board = probe_file(plan, image, "board", "platform/providers/bsp/stm32g474/model/nucleo-g474re.repl")
    vectors = probe_file(plan, image, "vectors", "tests/vectors/link-v1.json")
    script = probe_file(plan, image, "probe", "platform/providers/bsp/stm32g474/model/g474_renode.py")
    renode = os.environ.get("RENODE", "renode")
    result = subprocess.check_output([sys.executable, script, image / "app.elf", "--renode", renode,
                                      "--board", board, "--vectors", vectors],
                                     env=env, text=True, timeout=100)
    print(result, end="")
    version = subprocess.check_output([renode, "--version"], env=env, text=True, timeout=15).splitlines()[0]
    return {"passed": True, "level": "model", "model": "renode-nucleo-g474re", "model_version": version,
            "vector_results": result.splitlines()}
