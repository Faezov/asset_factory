"""Run Asset Factory CLI stages in their designated Python environment."""
import os
from pathlib import Path
import subprocess
import sys

from config.paths import APP_ROOT as ROOT, WORKSPACE_ENV, workspace_path

def run(script, *args, capture=False, python=sys.executable):
    cmd = [str(python), '-u', str(ROOT / script), *map(str, args)]
    env = {**os.environ, WORKSPACE_ENV: str(workspace_path())}
    print(f'\n=== {script} ===', flush=True)
    if not capture:
        subprocess.run(cmd, cwd=ROOT, env=env, check=True)
        return []
    # Stream generation logs and collect the exact filenames it reports.
    # Universal newline handling also handles the progress carriage returns.
    saved = []
    with subprocess.Popen(cmd, cwd=ROOT, env=env, stdout=subprocess.PIPE,
                          stderr=subprocess.STDOUT, text=True, errors='replace',
                          bufsize=1) as proc:
        try:
            for line in proc.stdout:
                print(line, end='', flush=True)
                if line.startswith('Saved: '):
                    path = Path(line[len('Saved: '):].strip())
                    if path.is_absolute() and path.suffix.lower() == '.glb':
                        saved.append(path.resolve())
            code = proc.wait()
        except KeyboardInterrupt:
            # The foreground terminal also signals the child; allow its finally
            # block to stop its owned ComfyUI server before escalating.
            try:
                proc.wait(timeout=25)
            except subprocess.TimeoutExpired:
                proc.terminate()
                proc.wait()
            raise
        if code:
            raise subprocess.CalledProcessError(code, cmd)
    return saved
