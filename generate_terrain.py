#!/usr/bin/env python3
"""Compatibility entry point for pipelines.environment.generate_terrain."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))

from shared.compat import redirect

redirect(__name__, "pipelines.environment.generate_terrain")
