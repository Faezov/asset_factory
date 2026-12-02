#!/usr/bin/env python3
"""Generate SFX locally with MOSS; automatically manage ComfyUI on port 8189."""
import argparse
from contextlib import contextmanager
import os
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import uuid
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError

LOADER = 'MOSS_SoundEffectV2Loader'
GENERATOR = 'MOSS_SoundEffectV2Generate'
REPO = 'OpenMOSS-Team/MOSS-SoundEffect-v2.0'
ROOT = Path(__file__).resolve().parent


def api(base, route, payload=None, timeout=30):
    data = json.dumps(payload).encode() if payload is not None else None
    req = Request(base + route, data=data, headers={'Content-Type': 'application/json'})
    try:
        with urlopen(req, timeout=timeout) as response:
            return json.load(response)
    except HTTPError as exc:
        raise RuntimeError(f'HTTP {exc.code}: {exc.read().decode(errors="replace")}') from exc



def running(base):
    try:
        return 'system' in api(base, '/system_stats', timeout=2)
    except (OSError, ValueError, RuntimeError):
        return False


@contextmanager
def server(args, base):
    if running(base):
        print(f'Reusing existing ComfyUI server: {base}', flush=True)
        yield
        return
    comfy = args.comfy_dir.expanduser().resolve()
    python = args.comfy_python.expanduser().absolute()
    if not (comfy / 'main.py').is_file():
        raise RuntimeError(f'ComfyUI main.py not found in {comfy}')
    if not python.is_file():
        raise RuntimeError(f'SFX Python not found: {python}')
    log = ROOT / 'logs' / 'comfyui_sfx.log'
    log.parent.mkdir(parents=True, exist_ok=True)
    env = os.environ.copy()
    env['PATH'] = str(python.parent) + os.pathsep + env.get('PATH', '')
    env.pop('PYTHONPATH', None)
    env.pop('PYTHONHOME', None)
    env['PYTHONNOUSERSITE'] = '1'
    print(f'Starting SFX ComfyUI; log: {log}', flush=True)
    with log.open('w') as handle:
        process = subprocess.Popen(
            [str(python), '-u', 'main.py', '--listen', '127.0.0.1', '--port', str(args.port)],
            cwd=comfy, env=env, stdout=handle, stderr=subprocess.STDOUT,
        )
        try:
            deadline = time.monotonic() + args.startup_timeout
            while True:
                if process.poll() is not None:
                    raise RuntimeError(f'ComfyUI exited ({process.returncode}); inspect {log}')
                if running(base):
                    break
                if time.monotonic() >= deadline:
                    raise RuntimeError(f'ComfyUI startup timed out; inspect {log}')
                time.sleep(1)
            print(f'SFX ComfyUI ready: {base}', flush=True)
            yield
        finally:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=15)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
            print('Stopped SFX ComfyUI started by this script.', flush=True)


def workflow(base, args):
    def schema(kind):
        info = api(base, '/object_info/' + kind).get(kind)
        if not info:
            raise RuntimeError(f'Missing node: {kind}. Check the SFX server on port {args.port}.')
        return info['input']

    def node(kind, inputs):
        groups = schema(kind)
        required = groups.get('required', {})
        available = {**required, **groups.get('optional', {})}
        unknown = set(inputs) - set(available)
        if unknown:
            raise RuntimeError(f'{kind}: installed schema lacks {sorted(unknown)}')
        for name, spec in required.items():
            if name not in inputs:
                opts = spec[1] if len(spec) > 1 and isinstance(spec[1], dict) else {}
                if 'default' in opts:
                    inputs[name] = opts['default']
                else:
                    raise RuntimeError(f'{kind}: additional required input {name}: {spec}')
        return {'class_type': kind, 'inputs': inputs}

    groups = schema(LOADER)
    model_spec = {**groups.get('required', {}), **groups.get('optional', {})}['model']
    choices = model_spec[0] if isinstance(model_spec[0], list) else model_spec[1].get('options', [])
    if not choices:
        raise RuntimeError(f'Cannot determine model choices: {model_spec}')
    model = REPO if REPO in choices else next((x for x in choices if 'MOSS-SoundEffect-v2.0' in x), choices[0])
    print(f'Model: {model}', flush=True)
    return {
        '1': node(LOADER, dict(model=model, manual_model_path='', device='cuda', dtype='auto',
                               weight_quantization=args.quantization, auto_download=True,
                               local_files_only=False, revision='', unload_comfy_models=True,
                               disable_torch_compile=True)),
        '2': node(GENERATOR, dict(moss_model=['1', 0], prompt=args.prompt,
                                  negative_prompt=args.negative, seconds=args.duration,
                                  num_inference_steps=args.steps, cfg_scale=args.cfg,
                                  sigma_shift=5.0, seed=args.seed,
                                  append_duration_suffix=True, preview=False)),
        '3': node('SaveAudio', dict(audio=['2', 0], filename_prefix='audio/moss_' + uuid.uuid4().hex[:12])),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('prompt', nargs='?')
    parser.add_argument('--check', action='store_true', help='Check server and node schemas without generation')
    parser.add_argument('--duration', type=float, default=5)
    parser.add_argument('--steps', type=int, default=100)
    parser.add_argument('--cfg', type=float, default=4.0)
    parser.add_argument('--seed', type=int, default=42)
    parser.add_argument('--negative', default='music, speech, voices')
    parser.add_argument('--quantization', choices=['auto', 'off', 'int8_convrot'], default='auto')
    parser.add_argument('--port', type=int, default=8189)
    parser.add_argument('--comfy-dir', type=Path, default=Path(__file__).resolve().parent.parent / 'ComfyUI-sfx')
    parser.add_argument('--comfy-python', type=Path, default=Path.home() / 'miniconda3/envs/sfx/bin/python')
    parser.add_argument('--startup-timeout', type=int, default=180)
    parser.add_argument('--timeout', type=int, default=3600)
    parser.add_argument('--overwrite', action='store_true')
    parser.add_argument('-o', '--output', type=Path, default=Path('generated/sfx/test.flac'))
    args = parser.parse_args()
    if not args.prompt and not args.check:
        parser.error('Supply a prompt or --check.')
    if not args.prompt:
        args.prompt = 'Gentle forest rain'
    if args.startup_timeout <= 0:
        parser.error('Startup timeout must be positive.')
    if not (0.1 <= args.duration <= 30 and 1 <= args.steps <= 300 and 0 <= args.cfg <= 20 and 0 <= args.seed < 2**64 and args.timeout > 0 and 1 <= args.port <= 65535):
        parser.error('Invalid duration, steps, CFG, seed, timeout or port.')
    output = args.output.expanduser().resolve()
    if output.suffix.lower() not in ('.flac', '.wav'):
        parser.error('Output must be .flac or .wav.')
    if not args.check and output.exists() and not args.overwrite:
        parser.error(f'Output exists: {output}; use --overwrite.')
    if not args.check and output.suffix.lower() == '.wav' and not shutil.which('ffmpeg'):
        parser.error('WAV export requires ffmpeg; choose .flac or install ffmpeg.')
    base = f'http://127.0.0.1:{args.port}'
    with server(args, base):
        graph = workflow(base, args)
        if args.check:
            print('SFX server and node schemas OK (inference not tested).', flush=True)
            return
        generate(base, args, output, graph)


def generate(base, args, output, graph):
    queued = api(base, '/prompt', {'prompt': graph, 'client_id': uuid.uuid4().hex})
    pid = queued['prompt_id']
    print(f'Queued: {pid}; {args.duration:g}s, {args.steps} steps, seed {args.seed}', flush=True)
    start = time.monotonic()
    last_print = start
    while True:
        record = api(base, '/history/' + pid).get(pid, {})
        status = record.get('status', {})
        if status.get('status_str') == 'error':
            raise RuntimeError(json.dumps(status.get('messages', []), indent=2))
        if status.get('completed') or '3' in record.get('outputs', {}):
            items = [i for v in record.get('outputs', {}).get('3', {}).values() if isinstance(v, list)
                     for i in v if isinstance(i, dict) and 'filename' in i]
            if not items:
                raise RuntimeError('SaveAudio returned no file.')
            item = items[0]
            if not item['filename'].lower().endswith('.flac'):
                raise RuntimeError(f'Unexpected output: {item}')
            query = urlencode({k: item.get(k, 'output' if k == 'type' else '') for k in ('filename', 'subfolder', 'type')})
            output.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(dir=output.parent) as directory:
                source = Path(directory) / 'audio.flac'
                with urlopen(base + '/view?' + query, timeout=120) as response, source.open('wb') as out:
                    shutil.copyfileobj(response, out)
                if not source.stat().st_size:
                    raise RuntimeError('Empty audio file.')
                if output.suffix.lower() == '.wav':
                    wav = Path(directory) / 'audio.wav'
                    subprocess.run(['ffmpeg', '-v', 'error', '-i', str(source), '-c:a', 'pcm_s16le', str(wav)], check=True)
                    source = wav
                if args.overwrite:
                    source.replace(output)
                else:
                    # Atomic no-clobber publication on the same filesystem.
                    output.hardlink_to(source)
            print(f'Saved: {output} ({time.monotonic()-start:.1f}s)', flush=True)
            return
        now = time.monotonic()
        if now - start > args.timeout:
            raise RuntimeError(f'Timed out; job may still be running on server: {pid}')
        if now - last_print >= 15:
            print(f'Waiting for server... {now-start:.0f}s elapsed', flush=True)
            last_print = now
        time.sleep(2)


if __name__ == '__main__':
    try:
        main()
    except KeyboardInterrupt:
        print('Interrupted. Jobs on an externally started server may still be running.', file=sys.stderr)
        sys.exit(130)
    except (RuntimeError, OSError, ValueError, KeyError, subprocess.CalledProcessError, URLError) as exc:
        print(f'Error: {exc}', file=sys.stderr)
        sys.exit(1)
