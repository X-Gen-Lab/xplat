"""Execute the two-port product probe against the sealed STM32G474 board model."""
import hashlib
import os
import subprocess
import sys


from xplat_engine.verification.process import program_identity
from xplat_engine.verification.fixture import model_access

def tool_identity(plan, env):
    return program_identity(env, os.environ.get("RENODE", "renode"))


def execute(plan, image, platform_root, env):
    model_access(plan, ("nucleo-g474re", "contract-v1"), observe=("uart.USART1", "uart.USART2"),
                 clocks=(("cpu", 16000000), ("apb1", 16000000), ("apb2", 16000000)))
    roles = {"probe": "platform/examples/hardware/dual-uart/check_model.py",
             "board": "platform/platform/providers/bsp/stm32g474/model/nucleo-g474re.repl"}
    if plan["test"].get("files") != roles:
        raise ValueError("dual-uart-renode needs the locked platform probe and G474 model")
    files = {}
    for role, key in roles.items():
        path = image.parent / key
        if hashlib.sha256(path.read_bytes()).hexdigest() != plan["inputs"].get(key):
            raise ValueError(f"changed dual UART {role}: {key}")
        files[role] = path
    bindings = plan["device_bindings"]
    ports = bindings["ports"].get("product.diagnostics", {})
    if set(ports) != {"debug", "motor"}:
        raise ValueError("dual-uart-renode needs debug and motor bindings for product.diagnostics")
    outputs = {}
    for alias, byte in (("debug", 0x44), ("motor", 0x4d)):
        device = bindings["instances"][ports[alias]]
        outputs[device["selector"]] = (byte, device["divisor"])
    if set(outputs) != {1, 2}:
        raise ValueError("dual-uart-renode requires USART1 and USART2")
    octets, divisors = zip(outputs[1], outputs[2])
    renode = os.environ.get("RENODE", "renode")
    cmd = [sys.executable, files["probe"], image / "app.elf", "--board", files["board"], "--renode", renode,
           "--expected-bytes", *map(str, octets), "--expected-divisors", *map(str, divisors)]
    result = subprocess.check_output(cmd, env=env, timeout=90, text=True)
    version = subprocess.check_output([renode, "--version"], env=env, timeout=20, text=True).splitlines()[0]
    return {"passed": True, "level": "model", "model": "renode-nucleo-g474re", "model_version": version,
            "capture": result.strip(), "uart1": {"octet": octets[0], "divisor": divisors[0]},
            "uart2": {"octet": octets[1], "divisor": divisors[1]}}
