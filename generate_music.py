#!/usr/bin/env python3
"""Generate instrumental music locally with ACE-Step 1.5 via ComfyUI.

    python3 generate_music.py --download-models
    python3 generate_music.py --check
    python3 generate_music.py 'Medieval forest ambience' --duration 30
    python3 generate_music.py --model xl-sft --download-models
    python3 generate_music.py --model xl-sft --check
    python3 generate_music.py 'Pastoral orchestral music' --model xl-sft --duration 60

No third-party Python packages are required by this wrapper.
"""
import argparse
import json
from pathlib import Path
import secrets
import shutil
import subprocess
import sys
import time
import uuid
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parent
MODEL_REPO = 'https://huggingface.co/Comfy-Org/ACE-Step-1.5/resolve/main/split_files/'
DIFFUSION_MODELS = {
    'turbo': 'diffusion_models/acestep_v1.5_turbo.safetensors',
    'xl-sft': 'diffusion_models/acestep_v1.5_xl_sft_bf16.safetensors',
    'xl-turbo': 'diffusion_models/acestep_v1.5_xl_turbo_bf16.safetensors',
}
LM_MODELS = {
    '1.7b': 'text_encoders/qwen_1.7b_ace15.safetensors',
    '4b': 'text_encoders/qwen_4b_ace15.safetensors',
}
TEXT_ENCODER = 'text_encoders/qwen_0.6b_ace15.safetensors'
VAE = 'vae/ace_1.5_vae.safetensors'
PRESETS = {
    'turbo': {'lm': '1.7b', 'steps': 8, 'cfg': 1.0, 'format': 'mp3'},
    'xl-sft': {'lm': '4b', 'steps': 50, 'cfg': 7.0, 'format': 'flac'},
    'xl-turbo': {'lm': '4b', 'steps': 8, 'cfg': 1.0, 'format': 'flac'},
}


def model_files(args):
    return (DIFFUSION_MODELS[args.model], TEXT_ENCODER, LM_MODELS[args.lm], VAE)


def api(base, endpoint, payload=None, timeout=20):
    data = None if payload is None else json.dumps(payload).encode()
    request = Request(base + endpoint, data=data,
                      headers={'Content-Type': 'application/json'} if data else {})
    try:
        with urlopen(request, timeout=timeout) as response:
            return json.load(response)
    except HTTPError as exc:
        raise RuntimeError(f'ComfyUI HTTP {exc.code}: {exc.read().decode(errors="replace")}') from exc


def running(base):
    try:
        return 'system' in api(base, '/system_stats', timeout=2)
    except (URLError, TimeoutError, OSError, ValueError, RuntimeError):
        return False


def download_models(comfy, files):
    if not shutil.which('wget'):
        raise RuntimeError('wget is required for --download-models (sudo apt install wget).')
    for name in files:
        target = comfy / 'models' / name
        if target.is_file() and target.stat().st_size > 0:
            print(f'Already present: {name}', flush=True)
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        partial = target.with_name(target.name + '.part')
        print(f'Downloading {name}', flush=True)
        subprocess.run(['wget', '-c', '-O', str(partial), MODEL_REPO + name], check=True)
        if partial.stat().st_size == 0:
            raise RuntimeError(f'Empty download: {name}')
        partial.replace(target)
    print('All four selected model files are present.')


def graph(args, seed, prefix):
    def node(kind, **inputs):
        return {'class_type': kind, 'inputs': inputs}
    diffusion, encoder, lm, vae = model_files(args)
    result = {
        '1': node('UNETLoader', unet_name=Path(diffusion).name, weight_dtype='default'),
        '2': node('DualCLIPLoader', clip_name1=Path(encoder).name,
                  clip_name2=Path(lm).name, type='ace', device='default'),
        '3': node('VAELoader', vae_name=Path(vae).name),
        '4': node('ModelSamplingAuraFlow', model=['1', 0], shift=3.0),
        '5': node('TextEncodeAceStepAudio1.5', clip=['2', 0],
                  tags=args.prompt + (', instrumental music, no vocals' if not args.lyrics else ''),
                  lyrics=args.lyrics or '[Instrumental]', seed=seed, bpm=args.bpm,
                  duration=float(args.duration), timesignature=args.timesig,
                  language='en' if args.lyrics else 'unknown', keyscale=args.key,
                  generate_audio_codes=not args.no_lm, cfg_scale=args.lm_cfg,
                  temperature=args.temperature, top_p=args.top_p, top_k=0, min_p=0.0),
        '6': node('ConditioningZeroOut', conditioning=['5', 0]),
        '7': node('EmptyAceStep1.5LatentAudio', seconds=float(args.duration), batch_size=1),
        '8': node('KSampler', model=['4', 0], positive=['5', 0], negative=['6', 0],
                  latent_image=['7', 0], seed=seed, steps=args.steps, cfg=args.cfg,
                  sampler_name='euler', scheduler='simple', denoise=1.0),
        '9': node('VAEDecodeAudio', samples=['8', 0], vae=['3', 0]),
    }
    if args.format == 'mp3':
        result['10'] = node('SaveAudioMP3', audio=['9', 0], filename_prefix=prefix, quality='320k')
    else:
        result['10'] = node('SaveAudio', audio=['9', 0], filename_prefix=prefix)
    return result


def verify_graph(base, workflow):
    # Check actual installed node definitions before queueing an expensive job.
    for spec in workflow.values():
        kind = spec['class_type']
        info = api(base, '/object_info/' + kind)
        if kind not in info:
            raise RuntimeError(f'Missing ComfyUI node: {kind}. Check your installed ComfyUI version.')
        groups = info[kind]['input']
        required = groups.get('required', {})
        available = {**required, **groups.get('optional', {})}
        supplied = spec['inputs']
        # Newer AuraFlow schemas expose a sampling widget; older ones do not.
        if kind == 'ModelSamplingAuraFlow' and 'sampling' in available:
            supplied.setdefault('sampling', 'flow')
        missing = set(required) - set(supplied)
        if missing:
            raise RuntimeError(f'{kind} requires additional inputs: {sorted(missing)}')
        # Some versions omit optional widgets; do not submit unrecognized inputs.
        for key in list(supplied):
            if key not in available:
                raise RuntimeError(f'{kind} has no input named {key}; installed node schema differs.')
            value = supplied[key]
            descriptor = available[key][0]
            if isinstance(descriptor, list) and not isinstance(value, list) and value not in descriptor:
                raise RuntimeError(f'{kind}.{key}: {value!r} unavailable. Check models or node version.')


def get_output(base, comfy, record, destination):
    files = []
    for values in record.get('outputs', {}).get('10', {}).values():
        if isinstance(values, list):
            files += [v for v in values if isinstance(v, dict) and 'filename' in v]
    if not files:
        raise RuntimeError('ComfyUI completed but no audio file was reported by the save node.')
    item = files[0]
    filename = item['filename']
    if not filename.lower().endswith(destination.suffix.lower()):
        raise RuntimeError(f'Unexpected audio format: {filename}')
    source = comfy / 'output' / item.get('subfolder', '') / filename
    destination.parent.mkdir(parents=True, exist_ok=True)
    tmp = destination.with_name(destination.name + '.part')
    try:
        if item.get('type', 'output') == 'output' and source.is_file():
            shutil.copyfile(source, tmp)
        else:
            query = urlencode({k: item.get(k, '') for k in ('filename', 'subfolder', 'type')})
            with urlopen(base + '/view?' + query, timeout=120) as src, tmp.open('wb') as out:
                shutil.copyfileobj(src, out)
        if tmp.stat().st_size == 0:
            raise RuntimeError('ComfyUI returned an empty audio file.')
        tmp.replace(destination)
    finally:
        if tmp.exists():
            tmp.unlink()


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('prompt', nargs='?', help='Music style and mood')
    parser.add_argument('--duration', type=float, default=60, help='Seconds (10–600; start with 30)')
    parser.add_argument('--bpm', type=int, default=65)
    parser.add_argument('--key', default='D minor', help='Musical key, e.g. D minor')
    parser.add_argument('--seed', type=int, help='Reuse a seed to reproduce a generation')
    parser.add_argument('--model', choices=PRESETS, default='turbo', help='Diffusion model (default: turbo)')
    parser.add_argument('--lm', choices=LM_MODELS, help='Planning model; defaults to 1.7b for Turbo, 4b for XL')
    parser.add_argument('--steps', type=int, help='Diffusion steps; defaults to 8 for Turbo, 50 for XL SFT')
    parser.add_argument('--cfg', type=float, help='Diffusion guidance; defaults to 1 for Turbo, 7 for XL SFT')
    parser.add_argument('--timesig', choices=['2', '3', '4', '6'], default='4', help='Time signature numerator')
    parser.add_argument('--temperature', type=float, default=0.85, help='Planning model sampling temperature')
    parser.add_argument('--lm-cfg', type=float, default=2.0, help='Planning model guidance')
    parser.add_argument('--top-p', type=float, default=0.9, help='Planning model nucleus sampling')
    parser.add_argument('--vram', choices=['auto', 'normal', 'low', 'high'], default='auto',
                        help='ComfyUI memory mode, only for servers launched by this script')
    parser.add_argument('--lyrics', default='', help='Optional lyrics; default is instrumental')
    parser.add_argument('--no-lm', action='store_true', help='Skip audio-code generation for a faster test')
    parser.add_argument('--format', choices=['mp3', 'flac'], help='Defaults to MP3 for Turbo, FLAC for XL')
    parser.add_argument('-o', '--output', type=Path)
    parser.add_argument('--overwrite', action='store_true')
    parser.add_argument('--download-models', action='store_true')
    parser.add_argument('--check', action='store_true', help='Verify local files and node schemas, without inference')
    parser.add_argument('--comfy-dir', type=Path, default=Path(__file__).resolve().parent.parent / 'ComfyUI')
    parser.add_argument('--comfy-python', type=Path, default=Path.home() / 'miniconda3/envs/asset3d/bin/python')
    parser.add_argument('--port', type=int, default=8188)
    parser.add_argument('--timeout', type=int, default=3600, help='Generation timeout in seconds')
    args = parser.parse_args()
    for key, value in PRESETS[args.model].items():
        if getattr(args, key) is None:
            setattr(args, key, value)
    if not (0 <= args.cfg <= 100 and 0 <= args.lm_cfg <= 100
            and 0 <= args.temperature <= 2 and 0 <= args.top_p <= 1):
        parser.error('Use CFG and LM CFG 0–100, temperature 0–2, top-p 0–1.')
    files = model_files(args)
    if not (10 <= args.duration <= 600 and 10 <= args.bpm <= 300 and 1 <= args.steps <= 100 and args.timeout > 0):
        parser.error('Use duration 10–600, BPM 10–300, steps 1–100 and a positive timeout.')
    if args.seed is not None and not 0 <= args.seed < 2**64:
        parser.error('Seed must be an unsigned 64-bit integer.')
    if not args.prompt and not (args.check or args.download_models):
        parser.error('Supply a music prompt, --check, or --download-models.')
    comfy = args.comfy_dir.expanduser().resolve()
    if not (comfy / 'main.py').is_file():
        raise RuntimeError(f'ComfyUI not found at {comfy}')
    if args.download_models:
        download_models(comfy, files)
        if not args.prompt and not args.check:
            return
    missing = [x for x in files if not (comfy / 'models' / x).is_file() or (comfy / 'models' / x).stat().st_size == 0]
    if missing:
        raise RuntimeError('Missing models:\n  ' + '\n  '.join(missing) + f'\nRun with --model {args.model} --lm {args.lm} --download-models first.')
    seed = args.seed if args.seed is not None else secrets.randbits(63)
    run_id = uuid.uuid4().hex[:12]
    destination = (args.output or ROOT / 'generated/music' / f'music_{run_id}.{args.format}').expanduser().resolve()
    if not args.check:
        if destination.suffix.lower() != '.' + args.format:
            raise RuntimeError(f'Output extension must be .{args.format}; select --format accordingly.')
        if destination.exists() and not args.overwrite:
            raise RuntimeError(f'Output exists: {destination}. Use --overwrite to replace it.')
    if not args.prompt:
        args.prompt = 'Instrumental ambient music'
    workflow = graph(args, seed, 'audio/asset_factory_' + run_id)
    base = f'http://127.0.0.1:{args.port}'
    process = None
    log_handle = None
    log = ROOT / 'logs' / 'comfyui_music.log'
    try:
        if not running(base):
            executable = args.comfy_python.expanduser()
            if not executable.is_file():
                raise RuntimeError(f'Python executable not found: {executable}')
            log.parent.mkdir(parents=True, exist_ok=True)
            log_handle = log.open('w')
            command = [str(executable), 'main.py', '--listen', '127.0.0.1', '--port', str(args.port)]
            if args.vram != 'auto':
                command.append('--' + args.vram + 'vram')
            print(f'Starting ComfyUI (VRAM: {args.vram}); log: {log}', flush=True)
            process = subprocess.Popen(command, cwd=comfy, stdout=log_handle, stderr=subprocess.STDOUT)
            deadline = time.monotonic() + 180
            while not running(base):
                if process.poll() is not None or time.monotonic() > deadline:
                    raise RuntimeError(f'ComfyUI did not start. Inspect {log}')
                time.sleep(2)
        else:
            print(f'Reusing existing ComfyUI server at {base}; its startup flags are unchanged.', flush=True)
            if args.vram != 'auto':
                print('Warning: --vram only applies when this script starts the server.', flush=True)
        print(f'Model: {args.model}; LM: {args.lm}; steps: {args.steps}; CFG: {args.cfg:g}; format: {args.format}', flush=True)
        verify_graph(base, workflow)
        if args.check:
            print('ACE-Step model files and node schemas OK (inference not tested).')
            return
        print(f'Generating {args.duration:g}s, {args.bpm} BPM, seed {seed}...', flush=True)
        queued = api(base, '/prompt', {'prompt': workflow, 'client_id': run_id})
        prompt_id = queued['prompt_id']
        print(f'Queued: {prompt_id}', flush=True)
        start = time.monotonic()
        last_print = start
        while True:
            record = api(base, '/history/' + prompt_id).get(prompt_id)
            if record:
                status = record.get('status', {})
                if status.get('status_str') == 'error':
                    raise RuntimeError('Generation failed:\n' + json.dumps(status.get('messages', []), indent=2))
                if status.get('completed') or record.get('outputs'):
                    get_output(base, comfy, record, destination)
                    print(f'Saved: {destination} ({destination.stat().st_size / 2**20:.1f} MiB)', flush=True)
                    print(f'Finished in {time.monotonic()-start:.1f}s; seed {seed}.')
                    return
            now = time.monotonic()
            if now - start > args.timeout:
                raise RuntimeError(f'Timed out after {args.timeout}s. Prompt ID: {prompt_id}')
            if now - last_print >= 15:
                print(f'Generating... {now-start:.0f}s elapsed', flush=True)
                last_print = now
            if process is not None and process.poll() is not None:
                raise RuntimeError(f'ComfyUI exited. Inspect {log}')
            time.sleep(2)
    finally:
        if process is not None:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=15)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
            print('Stopped ComfyUI server started by this script.')
        if log_handle is not None:
            log_handle.close()


if __name__ == '__main__':
    try:
        main()
    except KeyboardInterrupt:
        sys.exit(130)
    except (RuntimeError, OSError, ValueError, KeyError, subprocess.CalledProcessError) as exc:
        print(f'Error: {exc}', file=sys.stderr)
        sys.exit(1)
