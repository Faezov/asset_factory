#!/usr/bin/env python3
"""Run the local ComfyUI Pixal3D workflow from a single image."""
import argparse
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import time
import urllib.error
import urllib.request
import uuid

from config.paths import COMFY_DIR, CONDA_ROOT, pixal_workflow, workspace_path

ROOT = workspace_path()
COMFY = COMFY_DIR
CONDA = CONDA_ROOT / 'bin/conda'
BASE = 'http://127.0.0.1:8188'
TEMPLATE = pixal_workflow()
LOG = ROOT / 'logs' / 'comfyui.log'
SHAPE = 'trellis_2_shape_vae_bf16.safetensors'
TEXTURE = 'trellis_2_texture_vae_bf16.safetensors'


def api(path, data=None, timeout=10):
    req = urllib.request.Request(BASE + path,
        data=None if data is None else json.dumps(data).encode(),
        headers={'Content-Type': 'application/json'})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as response:
            return json.load(response)
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f'ComfyUI HTTP {exc.code}: {exc.read().decode(errors="replace")}') from exc


def ready():
    try:
        api('/system_stats', timeout=2)
        return True
    except (OSError, ValueError, RuntimeError):
        return False


def load_template():
    if TEMPLATE.exists():
        prompt = json.loads(TEMPLATE.read_text())
        if not isinstance(prompt, dict) or not prompt or not all(
            isinstance(n, dict) and 'class_type' in n and 'inputs' in n
            for n in prompt.values()
        ):
            raise RuntimeError('workflow.json must be exported in API format, not the visual graph format.')
        return prompt
    # History is usually lost when ComfyUI stops. Recover it if still available.
    if ready():
        for job in reversed(list(api('/history').values())):
            if job.get('status', {}).get('status_str') != 'success':
                continue
            prompt = job['prompt'][2]
            if any(n.get('class_type') == 'VaeDecodeStructureTrellis2' for n in prompt.values()) and any(
                n.get('class_type') == 'UNETLoader' and 'pixal3d' in n.get('inputs', {}).get('unet_name', '')
                for n in prompt.values()
            ):
                TEMPLATE.parent.mkdir(parents=True, exist_ok=True)
                TEMPLATE.write_text(json.dumps(prompt, indent=2))
                print(f'Recovered workflow: {TEMPLATE}', flush=True)
                return prompt
    raise RuntimeError(f'No API workflow found at {TEMPLATE}. Export your Pixal3D workflow once using File > Export Workflow (API), then retry.')


def patch_prompt(prompt, image_name, prefix, *, triangles=None, seed=None, steps=None):
    loaders = [n for n in prompt.values() if n['class_type'] == 'LoadImage']
    if len(loaders) != 1:
        raise RuntimeError(f'Expected one LoadImage node, found {len(loaders)}. Check your exported workflow.')
    loaders[0]['inputs']['image'] = image_name
    # Resolve VAE loaders via their connections, not hard-coded node IDs.
    roles = {'VaeDecodeStructureTrellis2': SHAPE, 'VaeDecodeShapeTrellis': SHAPE,
             'VaeDecodeTextureTrellis': TEXTURE}
    patched = set()
    for node in prompt.values():
        model = roles.get(node['class_type'])
        if model:
            link = node['inputs'].get('vae')
            if not isinstance(link, list) or len(link) != 2:
                raise RuntimeError(f'Unexpected VAE connection on {node["class_type"]}')
            loader = prompt.get(str(link[0]), {})
            if loader.get('class_type') != 'VAELoader':
                raise RuntimeError(f'Expected a direct VAELoader connection on {node["class_type"]}')
            loader['inputs']['vae_name'] = model
            patched.add(model)
    if patched != {SHAPE, TEXTURE}:
        raise RuntimeError('Could not locate both TRELLIS VAE loaders in the workflow.')
    if triangles is not None:
        decimator, = [n for n in prompt.values() if n['class_type'] == 'DecimateMesh']
        decimator['inputs']['target_face_count'] = triangles
    for node in prompt.values():
        if node['class_type'] == 'KSampler':
            if seed is not None:
                node['inputs']['seed'] = seed
            if steps is not None:
                node['inputs']['steps'] = steps
    saves = [n for n in prompt.values() if n['class_type'] in ('SaveGLB', 'Save3DAdvanced')]
    if not saves:
        raise RuntimeError('No supported 3D save node found.')
    for i, node in enumerate(saves):
        node['inputs']['filename_prefix'] = f'3d/{prefix}' + (f'_{i}' if len(saves) > 1 else '')
    return prompt


def stop_server(proc):
    if proc is None or proc.poll() is not None:
        return
    print('Stopping the ComfyUI server started by this script.', flush=True)
    try:
        os.killpg(proc.pid, signal.SIGTERM)
        proc.wait(timeout=20)
    except subprocess.TimeoutExpired:
        os.killpg(proc.pid, signal.SIGKILL)
        proc.wait()
    except ProcessLookupError:
        pass


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('image', type=Path, help='Input PNG or JPG')
    parser.add_argument('--triangles', type=int, help='Face target before UV unwrapping')
    parser.add_argument('--seed', type=int, help='Set the seed of all workflow samplers')
    parser.add_argument('--steps', type=int, help='Set the step count of all workflow samplers')
    parser.add_argument('--progress-file', type=Path, help='Write active ComfyUI node and step counters for Studio')
    parser.add_argument('--output-dir', type=Path, default=ROOT/'generated')
    args = parser.parse_args()
    if args.triangles is not None and not 1000 <= args.triangles <= 1000000:
        parser.error('Triangle budget must be between 1,000 and 1,000,000')
    if args.steps is not None and not 1 <= args.steps <= 64:
        parser.error('Steps must be between 1 and 64')
    if args.seed is not None and not 0 <= args.seed <= 2**32-1:
        parser.error('Seed must be an unsigned 32-bit integer')
    source = args.image.expanduser().resolve()
    if not source.is_file() or source.suffix.lower() not in ('.png', '.jpg', '.jpeg', '.webp'):
        raise RuntimeError(f'Not a supported image file: {source}')
    prompt = load_template()
    for model in (SHAPE, TEXTURE):
        if not (COMFY / 'models/vae' / model).is_file():
            raise RuntimeError(f'Missing VAE: {model}')
    prefix = f'{source.stem}_{uuid.uuid4().hex[:8]}'
    # Keep ComfyUI filenames simple, even if the original has spaces or punctuation.
    prefix = ''.join(c if c.isalnum() or c in '_-' else '_' for c in prefix)
    image_name = prefix + source.suffix.lower()
    patch_prompt(prompt, image_name, prefix, triangles=args.triangles, seed=args.seed, steps=args.steps)
    server = None
    log = None
    staged = COMFY / 'input' / image_name
    submitted = False
    completed = False
    progress = None
    try:
        if not ready():
            if not CONDA.is_file() or not (COMFY / 'main.py').is_file():
                raise RuntimeError('Check ASSET_FACTORY_CONDA and ASSET_FACTORY_COMFYUI.')
            LOG.parent.mkdir(parents=True, exist_ok=True)
            log = LOG.open('w')
            print(f'Starting ComfyUI; server log: {LOG}', flush=True)
            server = subprocess.Popen([str(CONDA), 'run', '--no-capture-output', '-n', 'asset3d',
                'python', 'main.py', '--lowvram', '--listen', '127.0.0.1', '--port', '8188'],
                cwd=COMFY, stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
            deadline = time.monotonic() + 180
            while not ready():
                if server.poll() is not None:
                    raise RuntimeError(f'ComfyUI exited during startup. See {LOG}')
                if time.monotonic() > deadline:
                    raise RuntimeError(f'ComfyUI did not start. See {LOG}')
                time.sleep(1)
        else:
            print('Using existing ComfyUI server.', flush=True)
        staged.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, staged)
        client_id = str(uuid.uuid4())
        if args.progress_file:
            from backends.progress import GenerationProgress
            try:
                progress = GenerationProgress(args.progress_file, prompt, BASE.replace('http://','ws://'), client_id)
            except Exception as exc:
                print(f'Node progress unavailable: {exc}', flush=True)
        result = api('/prompt', {'prompt': prompt, 'client_id': client_id}, timeout=30)
        job_id = result['prompt_id']
        submitted = True
        print(f'Generating {source.name} (job {job_id})', flush=True)
        start = time.monotonic()
        while True:
            if server is not None and server.poll() is not None:
                raise RuntimeError(f'ComfyUI exited during generation. See {LOG}')
            if progress:
                try:
                    progress.drain(job_id)
                except Exception as exc:
                    print(f'Node progress ended: {exc}', flush=True)
                    progress.close()
                    progress = None
            history = api(f'/history/{job_id}')
            if job_id in history:
                completed = True
                status = history[job_id].get('status', {})
                if status.get('status_str') != 'success':
                    raise RuntimeError('Generation failed: ' + json.dumps(status, indent=2))
                break
            elapsed = time.monotonic() - start
            if elapsed > 3600:
                raise RuntimeError('Generation timed out after one hour.')
            print(f'Processing... {elapsed:.0f}s', end='\r', flush=True)
            time.sleep(3)
        models = sorted((COMFY / 'output/3d').glob(prefix + '*.glb'))
        if not models:
            raise RuntimeError('Job succeeded but no matching GLB was found in output/3d.')
        out = args.output_dir.expanduser().resolve()
        out.mkdir(parents=True, exist_ok=True)
        for i, model in enumerate(models):
            destination = out / (prefix + (f'_{i+1}' if len(models) > 1 else '') + '.glb')
            shutil.copy2(model, destination)
            print(f'\nSaved: {destination}', flush=True)
        print(f'Finished in {time.monotonic()-start:.1f}s.', flush=True)
    finally:
        if progress:
            progress.close()
        stop_server(server)
        if log is not None:
            log.close()
        # A reused server may still be processing an interrupted job; keep its input.
        if server is not None or completed or not submitted:
            staged.unlink(missing_ok=True)


if __name__ == '__main__':
    try:
        main()
    except KeyboardInterrupt:
        sys.exit('\nInterrupted.')
    except (OSError, ValueError, RuntimeError, KeyError) as exc:
        sys.exit(f'Error: {exc}')
