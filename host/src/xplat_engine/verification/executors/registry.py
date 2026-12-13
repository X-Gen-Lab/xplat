"""Select a runner that can observe an already linked image."""
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from xplat_engine.infrastructure.files import require
from xplat_engine.plugins.actions import BoundPlugin
from xplat_engine.plugins.discovery import select_plugin


BUILTIN_EXECUTORS = frozenset({
    "avr_pins", "dual_uart_renode", "esp32s3_qemu", "esp_qemu", "host", "link_avr", "link_posix", "link_renode",
    "renode_cortex", "renode_rv32", "stream_vectors", "ucsim", "zephyr_native",
})


@dataclass(frozen=True)
class Executor:
    """Execute a frozen plan and return observed pass or failure evidence."""

    execute: Callable[[dict, Path, Path, dict[str, str]], dict]
    tool_identity: Callable[[dict, dict[str, str]], dict] | None = None


def load_executor(name) -> tuple[Executor, dict]:
    runner, identity = select_plugin("executors", name, __package__, BUILTIN_EXECUTORS)
    execute = getattr(runner, "execute", runner)
    identify = getattr(runner, "tool_identity", None)
    implementation = execute.implementation if isinstance(execute, BoundPlugin) else execute
    require(callable(implementation), f"{name}: executor must be callable or provide execute()")
    require(identify is None or callable(identify), f"{name}: executor tool_identity must be callable")
    return Executor(execute, identify), identity
