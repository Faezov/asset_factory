#!/usr/bin/env python3
"""Build an optimized animated humanoid GLB from an image or a textured GLB.

Place beside generate3d.py, rig3d.py, optimized3d_v2.py and render3d.py.
The V2 optimizer validates mesh deformation and performs an independent GLB
round trip before publishing. Supports one animation per build.
Uses the existing backend launchers; no additional Python packages required.

Examples:
  python3 build_character.py input/female.png --animation animations/walking.fbx --preview-blend
  python3 build_character.py generated/female.glb --animation animations/idle.fbx --preview --preview-blend
"""
import argparse
import json
import os
from pathlib import Path
import subprocess
import struct
import sys
import tempfile

from config.paths import APP_ROOT as ROOT, WORKSPACE_ENV, workspace_path
IMAGES = {'.png', '.jpg', '.jpeg', '.webp'}


def absolute(value):
    return Path(value).expanduser().resolve()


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


def verify(model, budget):
    # V2 already verifies sampled world-space poses in Blender. Keep a small
    # independent structural check here, without importing the old optimizer.
    with model.open('rb') as f:
        header = f.read(12)
        if len(header) != 12:
            raise RuntimeError('Truncated GLB header.')
        magic, version, size = struct.unpack('<4sII', header)
        if magic != b'glTF' or version != 2 or size != model.stat().st_size:
            raise RuntimeError('Invalid GLB container.')
        chunk = f.read(8)
        if len(chunk) != 8:
            raise RuntimeError('Missing GLB JSON chunk.')
        length, kind = struct.unpack('<I4s', chunk)
        if kind != b'JSON' or length > size - 20:
            raise RuntimeError('Invalid GLB JSON chunk.')
        doc = json.loads(f.read(length))
    accessors = doc.get('accessors', [])
    triangles = 0
    for mesh in doc.get('meshes', []):
        for prim in mesh.get('primitives', []):
            if prim.get('mode', 4) == 4:
                idx = prim.get('indices', prim.get('attributes', {}).get('POSITION'))
                if idx is not None:
                    triangles += accessors[idx]['count'] // 3
    stats = dict(triangles=triangles, skins=len(doc.get('skins', [])),
                 animations=len(doc.get('animations', [])),
                 materials=len(doc.get('materials', [])), images=len(doc.get('images', [])))
    if not stats['triangles'] or not stats['skins']:
        raise RuntimeError('Final GLB has no triangles or skin.')
    if not any(clip.get('channels') and clip.get('samplers')
               for clip in doc.get('animations', [])):
        raise RuntimeError('Final GLB contains no nonempty animation clip.')
    if stats['triangles'] > budget * 1.05:
        print('Warning: triangle target exceeded (approximate budget).', flush=True)
    return stats


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('source', type=absolute, help='Humanoid image or textured GLB')
    p.add_argument('--animation', required=True, type=absolute, help='Compatible Mixamo-style motion FBX')
    p.add_argument('-o', '--output', type=absolute, help='Final GLB (default: generated/SOURCE_ANIMATION_optimized.glb)')
    p.add_argument('--triangles', type=int, default=50000)
    p.add_argument('--pose', choices=('T-pose', 'A-pose', 'No'), default='T-pose')
    p.add_argument('--fingers', action='store_true')
    p.add_argument('--normals', action='store_true')
    p.add_argument('--rig-repo', type=absolute, help='Make-It-Animatable checkout for rig3d.py')
    p.add_argument('--preserve-source', action='store_true',
                   help='Weld UV borders, recover source orientation and restore the Pixal3D PBR material')
    repair = p.add_mutually_exclusive_group()
    repair.add_argument('--corrected-albedo', type=absolute, help='Matching corrected PNG, implies --preserve-source')
    repair.add_argument('--atlas-profile', type=absolute, help='Calibrated atlas repair JSON, implies --preserve-source')
    p.add_argument('--reference', type=absolute, help='Reference image for --atlas-profile with a GLB source')
    p.add_argument('--preview', action='store_true', help='Render an optional 1024px preview of the final GLB')
    p.add_argument('--preview-blend', action='store_true', help='Save V2 verified Blender inspection scene beside GLB')
    p.add_argument('--blender', help='Blender executable for optimization and optional rendering (default: BLENDER_BIN or blender)')
    p.add_argument('--side', choices=('left','right','front','back'), default='front')
    p.add_argument('--overwrite', action='store_true', help='Replace final GLB and requested previews after successful build')
    a = p.parse_args()
    if not a.source.is_file() or a.source.suffix.lower() not in IMAGES | {'.glb'}:
        p.error('Source must be an existing PNG, JPG, JPEG, WEBP or GLB.')
    if not a.animation.is_file() or a.animation.suffix.lower() != '.fbx':
        p.error('Animation must be an existing FBX.')
    if a.triangles < 4:
        p.error('--triangles must be at least 4.')
    preserve = a.preserve_source or a.corrected_albedo or a.atlas_profile
    if a.corrected_albedo and (a.source.suffix.lower() != '.glb' or not a.corrected_albedo.is_file()):
        p.error('--corrected-albedo requires an existing PNG and its original source GLB.')
    if a.reference and not a.atlas_profile:
        p.error('--reference applies to --atlas-profile.')
    reference = a.reference or (a.source if a.source.suffix.lower() in IMAGES else None)
    if a.atlas_profile and (not a.atlas_profile.is_file() or not reference or not reference.is_file()):
        p.error('--atlas-profile requires an existing profile and its reference image.')
    out = a.output or workspace_path() / 'generated' / f'{a.source.stem}_{a.animation.stem}_optimized.glb'
    out = out.resolve()
    if out.suffix.lower() != '.glb' or out == a.source:
        p.error('Output must be a different GLB file from the source.')
    if out.exists() and (not out.is_file() or not a.overwrite):
        p.error(f'Output exists: {out}. Choose another name or use --overwrite for a file.')
    blend = out.with_suffix('.blend')
    if a.preview_blend and blend.exists() and (not blend.is_file() or not a.overwrite):
        p.error(f'Blender preview exists: {blend}. Choose another name or use --overwrite for a file.')
    needed = ['rig3d.py', 'optimized3d_v2.py']
    if a.source.suffix.lower() in IMAGES:
        needed += ['generate3d.py']
    if a.preview:
        needed += ['render3d.py']
    for script in needed:
        if not (ROOT / script).is_file():
            p.error(f'Missing pipeline script: {ROOT / script}')
    preview = out.with_name(out.stem + '_sprites')
    if a.preview and (preview / 'preview_0001.png').exists() and not a.overwrite:
        p.error(f'Preview already exists: {preview}. Use --overwrite or another output.')
    if a.preview and preview.exists() and not preview.is_dir():
        p.error(f'Preview path is not a directory: {preview}')

    mesh = a.source
    if mesh.suffix.lower() in IMAGES:
        files = run('generate3d.py', mesh, capture=True)
        if len(files) != 1 or not files[0].is_file():
            raise RuntimeError('Image generation did not report exactly one existing GLB. '
                               'Select the desired generated GLB and rerun with it as source.')
        mesh = files[0]
        print(f'Generated source retained: {mesh}', flush=True)
    else:
        print(f'Using existing mesh: {mesh}', flush=True)

    out.parent.mkdir(parents=True, exist_ok=True)
    # Stage intermediate and final files on the destination filesystem. Never
    # replace a previous final GLB until all required structural checks pass.
    with tempfile.TemporaryDirectory(prefix='.character_build_', dir=out.parent) as d:
        work = Path(d)
        rigged = work / 'rigged.fbx'
        final = work / 'character.glb'
        albedo = a.corrected_albedo
        if a.atlas_profile:
            from rig3d import DEFAULT_ENV
            albedo = work / 'corrected_albedo.png'
            run('repair_character_atlas.py', '--source', mesh, '--reference', reference,
                '--profile', a.atlas_profile, '--output', albedo, python=DEFAULT_ENV/'bin/python')
        flags = ['--pose', a.pose]
        if a.rig_repo:
            flags += ['--repo', a.rig_repo]
        if a.fingers:
            flags += ['--fingers']
        if a.normals:
            flags += ['--normals']
        run('rig3d.py', mesh, '--animation', a.animation, '-o', rigged, *flags)
        if not rigged.is_file() or not rigged.stat().st_size:
            raise RuntimeError('Rigging did not produce an FBX.')
        proxy = work / 'optimized.glb' if preserve else final
        blender = ['--blender', a.blender] if a.blender else []
        preview_args = ['--preview-blend'] if a.preview_blend else []
        opt_args = [rigged, '--triangles', a.triangles, '-o', proxy, *blender]
        opt_args += ['--weld-seams'] if preserve else preview_args
        run('optimized3d_v2.py', *opt_args)
        if preserve:
            correction = ['--albedo', albedo] if albedo else []
            run('finish_character.py', proxy, '--source', mesh, '--rigged-fbx', rigged,
                '-o', final, *correction, *blender, *preview_args)
        stats = verify(final, a.triangles)
        staged_blend = final.with_suffix('.blend')
        if a.preview_blend and (not staged_blend.is_file() or not staged_blend.stat().st_size):
            raise RuntimeError('V2 did not produce the requested Blender inspection scene.')
        # The GLB and packed .blend are staged until V2 and structural checks pass.
        if a.overwrite:
            if a.preview_blend:
                staged_blend.replace(blend)
            final.replace(out)
        else:
            # Each publication is atomic and refuses to clobber an existing file.
            # If publication of the GLB fails, remove only the preview we linked.
            if a.preview_blend:
                blend.hardlink_to(staged_blend)
            try:
                out.hardlink_to(final)
            except OSError:
                if a.preview_blend and blend.exists() and blend.samefile(staged_blend):
                    blend.unlink()
                raise
    print('\n=== Character build complete ===', flush=True)
    print(json.dumps(stats, indent=2), flush=True)
    print(f'Final GLB: {out}', flush=True)
    if a.preview_blend:
        import shlex
        print(f'Blender inspection: {blend}', flush=True)
        print(f'Open: {shlex.quote(a.blender or "blender")} {shlex.quote(str(blend))}', flush=True)
    if a.preview:
        args = [out, '--preview', '--side', a.side, '--size', '1024', '-o', preview]
        if a.overwrite:
            args += ['--overwrite']
        if a.blender:
            args += ['--blender', a.blender]
        try:
            run('render3d.py', *args)
        except subprocess.CalledProcessError as exc:
            raise RuntimeError(f'GLB build succeeded at {out}, but optional preview failed (exit {exc.returncode}).') from exc
        if not (preview / 'preview_0001.png').is_file():
            raise RuntimeError(f'GLB build succeeded at {out}, but preview file is missing.')
        print(f'Preview: {preview / "preview_0001.png"}', flush=True)
    print('Inspect animation playback, deformation and loop quality before game use.', flush=True)


if __name__ == '__main__':
    try:
        main()
    except KeyboardInterrupt:
        sys.exit('\nInterrupted.')
    except (OSError, RuntimeError, ValueError, KeyError, IndexError, subprocess.CalledProcessError) as exc:
        sys.exit(f'Build failed: {exc}')
