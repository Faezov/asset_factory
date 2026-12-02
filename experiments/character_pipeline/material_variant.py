"""Historical experiment CLI for the shared finishing operation."""
import argparse
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
from finish_character import restore

if __name__ == '__main__':
    p = argparse.ArgumentParser()
    p.add_argument('model', type=Path)
    p.add_argument('output', type=Path)
    p.add_argument('--corrected', action='store_true')
    p.add_argument('--align', type=Path)
    a = p.parse_args()
    restore(HERE/'source.glb', a.model, a.output, HERE/'corrected_albedo.png' if a.corrected else None, a.align)
