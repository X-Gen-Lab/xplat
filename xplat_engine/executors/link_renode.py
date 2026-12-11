"""Observe link-v1 on the G474 USART2 with the static FreeRTOS task running."""
import os
import subprocess
import sys

from xplat_engine.link_probes import probe_file


def execute(plan, image, platform_root, env):
    probe_file(plan, image, "board", "ports/g474/simulation/nucleo-g474re.repl")
    probe_file(plan, image, "vectors", "tests/vectors/link-v1.json")
    script = probe_file(plan, image, "probe", "runtime/tests/g474_renode.py")
    renode = os.environ.get("RENODE", "renode")
    result = subprocess.check_output([sys.executable, script, image / "app.elf", "--renode", renode],
                                     env=env, text=True, timeout=100)
    print(result, end="")
    version = subprocess.check_output([renode, "--version"], env=env, text=True, timeout=15).splitlines()[0]
    return {"passed": True, "level": "model", "model": "renode-nucleo-g474re", "model_version": version,
            "vector_results": result.splitlines()}
