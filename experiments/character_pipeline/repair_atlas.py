"""Original experiment entry point for the shared profile-based atlas repair."""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))
from repair_character_atlas import main

if __name__ == '__main__':
    if len(sys.argv) == 1:
        sys.argv.extend(map(str, ['--source', HERE/'source.glb', '--reference', ROOT/'input/bald-guy.png',
                                 '--profile', HERE/'bald_guy_atlas.json', '--output', HERE/'corrected_albedo.png',
                                 '--metrics', HERE/'atlas_metrics.json']))
    main()
