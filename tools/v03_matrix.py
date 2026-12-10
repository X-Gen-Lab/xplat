#!/usr/bin/env python3
"""Compatibility entry for the six-target matrix, also used by the current release."""
from pathlib import Path
import runpy

if __name__ == "__main__":
    runpy.run_path(str(Path(__file__).with_name("release_matrix.py")), run_name="__main__")
