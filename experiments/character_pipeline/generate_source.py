"""Run the existing Pixal3D launcher, keeping this run's log and source together."""
import contextlib
import hashlib
import io
import json
from pathlib import Path
import shutil
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))
import generate3d

if __name__ == '__main__':
    image = ROOT / 'input/bald-guy.png'
    target = HERE / 'source.glb'
    if target.exists():
        sys.exit(f'Already generated: {target}')
    generate3d.LOG = HERE / 'comfyui.log'
    sys.argv = ['generate3d.py', str(image)]
    with (HERE / 'generation.log').open('w') as log, contextlib.redirect_stdout(log):
        generate3d.main()
    saved = [Path(s[7:]) for s in (HERE / 'generation.log').read_text().splitlines() if s.startswith('Saved: ')]
    if len(saved) != 1:
        raise RuntimeError(f'Expected one generated file, found {saved}')
    shutil.copy2(saved[0], target)
    def sha(p):
        return hashlib.sha256(p.read_bytes()).hexdigest()
    (HERE / 'generation.json').write_text(json.dumps(dict(image_sha256=sha(image),
        workflow_sha256=sha(generate3d.TEMPLATE), source_sha256=sha(target), generated=str(saved[0].relative_to(ROOT))), indent=2))
    print(target)
