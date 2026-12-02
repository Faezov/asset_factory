"""Use the same GLB reader as the production finisher."""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from character_glb import Glb

__all__ = ['Glb']
