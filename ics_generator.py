#!/usr/bin/env python3
"""Compat shim for running the CLI without installing the package."""

from __future__ import annotations

import sys
from pathlib import Path

SRC_DIR = Path(__file__).resolve().parent / "src"
if SRC_DIR.exists():
    sys.path.insert(0, str(SRC_DIR))

from ics_generator.cli import main

if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
