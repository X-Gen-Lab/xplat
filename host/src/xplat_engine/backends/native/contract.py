"""Frozen compiler observations and CMake data escaping shared by native SDK adapters."""
from dataclasses import dataclass
from pathlib import Path

from xplat_engine.infrastructure.files import require


@dataclass(frozen=True)
class NativeBuild:
    directory: Path
    env: dict
    units: dict
    inputs: dict


def cmake_string(text):
    require(";" not in text and "]=]" not in text, f"unsupported CMake path: {text!r}")
    return "[=[" + text + "]=]"
