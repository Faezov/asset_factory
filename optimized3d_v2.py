#!/usr/bin/env python3
"""Compatibility entry point for pipelines.characters.optimized3d_v2."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))

from shared.compat import redirect

redirect(__name__, "pipelines.characters.optimized3d_v2")
