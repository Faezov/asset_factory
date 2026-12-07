#!/usr/bin/env python3
"""Compatibility entry point for pipelines.characters.character_registration."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))

from shared.compat import redirect

redirect(__name__, "pipelines.characters.character_registration")
