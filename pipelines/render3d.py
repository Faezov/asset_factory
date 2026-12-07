#!/usr/bin/env python3
"""Render animated FBX/GLB assets to fixed-camera RGBA sprites and a sprite sheet.

Run from ordinary Python; invokes Blender in a separate background process.
Examples:
  python3 render3d.py generated/ranger_walking.fbx --preview
  python3 render3d.py generated/ranger_walking.fbx --side right
"""
import argparse
import importlib.util
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile


def path(value):
    return Path(value).expanduser().resolve()


def parser():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('model', type=path, help='Animated FBX or GLB')
    p.add_argument('-o', '--output', type=path, help='Output folder (default: INPUT_STEM_sprites beside input)')
    p.add_argument('--size', type=int, default=512, help='Square frame size in pixels (default: 512)')
    p.add_argument('--columns', type=int, default=8, help='Sprite sheet columns (default: 8)')
    p.add_argument('--fps', type=float, default=30, help='Source animation FPS (default: 30)')
    p.add_argument('--start', type=int, help='First source frame (default: detected animation start)')
    p.add_argument('--end', type=int, help='Last source frame, inclusive (default: detected animation end)')
    p.add_argument('--frames', type=int, help='Number of equally spaced samples (default: all integer source frames)')
    p.add_argument('--preview', action='store_true', help='Render only one frame with full-cycle framing')
    p.add_argument('--preview-frame', type=int, default=1, help='Preview sample number, 1-based (default: 1)')
    p.add_argument('--side', choices=('left', 'right', 'front', 'back'), default='left', help='Camera position: left=-X, right=+X, front=-Y, back=+Y; assumes model faces -Y')
    p.add_argument('--angle', type=float, help='Override camera position, degrees from +X toward +Y')
    p.add_argument('--yaw', type=float, default=12, help='Rotate side camera toward the front by this many degrees (default: 12); ignored with --angle')
    p.add_argument('--elevation', type=float, default=8, help='Camera elevation above horizontal in degrees (default: 8)')
    p.add_argument('--lighting', choices=('cinematic', 'studio'), default='cinematic', help='Lighting preset (default: cinematic)')
    p.add_argument('--exposure', type=float, help='Exposure in stops (default: -0.7 cinematic, 0 studio)')
    p.add_argument('--light-strength', type=float, default=1.0, help='Multiplier for area lights and world strength (default: 1)')
    p.add_argument('--margin', type=float, default=0.08, help='Minimum empty border fraction (default: 0.08)')
    p.add_argument('--ortho-scale', type=float, help='Fixed camera width in world units for matching assets; errors if too small')
    p.add_argument('--engine', choices=('eevee', 'cycles'), default='eevee')
    p.add_argument('--device', choices=('auto', 'optix', 'cuda', 'cpu'), default='auto', help='Cycles device only (default: auto)')
    p.add_argument('--samples', type=int, default=32, help='Render samples (default: 32)')
    p.add_argument('--blender', help='Path to Blender executable (or set BLENDER_BIN)')
    p.add_argument('--save-blend', action='store_true', help='Save a packed Blender scene for inspection')
    p.add_argument('--overwrite', action='store_true', help='Allow replacement of existing output files')
    return p


def find_blender(explicit):
    candidate = explicit or os.environ.get('BLENDER_BIN') or 'blender'
    found = shutil.which(os.path.expanduser(candidate))
    if found:
        return found
    if not explicit and not os.environ.get('BLENDER_BIN'):
        for candidate in (Path('/snap/bin/blender'), Path('/usr/bin/blender'), Path('/usr/local/bin/blender')):
            if candidate.is_file() and os.access(candidate, os.X_OK):
                return str(candidate)
    raise SystemExit('Blender executable not found. Use --blender /full/path/to/blender or set BLENDER_BIN.')


def main():
    p = parser()
    a = p.parse_args()
    if not a.model.is_file() or a.model.suffix.lower() not in ('.fbx', '.glb', '.gltf'):
        p.error('Provide an existing FBX, GLB or glTF file.')
    if not (1 <= a.size <= 4096 and a.columns >= 1 and a.fps > 0 and a.samples >= 1):
        p.error('Invalid size, columns, FPS or sample count.')
    if not 0 <= a.margin < 0.45 or (a.frames is not None and a.frames < 1):
        p.error('Margin must be in [0, 0.45); frames must be positive.')
    if not math.isfinite(a.elevation) or not -80 <= a.elevation <= 80:
        p.error('--elevation must be between -80 and 80 degrees.')
    if not math.isfinite(a.yaw) or not -90 <= a.yaw <= 90:
        p.error('--yaw must be between -90 and 90 degrees.')
    if a.angle is not None and not math.isfinite(a.angle):
        p.error('--angle must be finite.')
    if not math.isfinite(a.light_strength) or a.light_strength <= 0:
        p.error('--light-strength must be finite and positive.')
    if a.exposure is not None and (not math.isfinite(a.exposure) or not -10 <= a.exposure <= 10):
        p.error('--exposure must be between -10 and 10 stops.')
    if a.ortho_scale is not None and a.ortho_scale <= 0:
        p.error('--ortho-scale must be positive.')
    if a.start is not None and a.end is not None and a.end < a.start:
        p.error('--end must be >= --start.')
    if a.preview_frame < 1 or (a.engine == 'eevee' and a.device != 'auto'):
        p.error('Preview sample must be positive; --device is for Cycles only.')
    out = a.output or a.model.with_name(a.model.stem + '_sprites')
    if out.exists() and not out.is_dir():
        p.error('Output must be a directory.')
    if not a.overwrite and out.exists() and not a.preview:
        if any((out / name).exists() for name in ('frames', 'spritesheet.png', 'animation.json')):
            p.error(f'Output already contains a render: {out}. Use --overwrite or a new -o folder.')
    if not a.overwrite and a.preview and (out / f'preview_{a.preview_frame:04d}.png').exists():
        p.error('Preview exists; use --overwrite or another --preview-frame.')
    blender = find_blender(a.blender)
    cfg = vars(a).copy()
    cfg.update(model=str(a.model), output=str(out))
    out.mkdir(parents=True, exist_ok=True)
    # Stage the manifest separately so a failed render cannot be mistaken for success.
    with tempfile.TemporaryDirectory(prefix='render3d_') as tmp:
        cfgfile = Path(tmp) / 'config.json'
        result = Path(tmp) / 'result.json'
        cfg['result'] = str(result)
        cfgfile.write_text(json.dumps(cfg))
        print(f'Blender: {blender}\nInput: {a.model}\nOutput: {out}', flush=True)
        cmd = [blender, '--background', '--factory-startup', '--python-exit-code', '1',
               '--python', str(Path(__file__).resolve()), '--', '--worker', str(cfgfile)]
        subprocess.run(cmd, check=True)
        if not result.is_file():
            raise SystemExit('Blender did not report a completed render.')
        manifest = json.loads(result.read_text())
        if a.preview:
            print(f"Preview saved: {out / manifest['files'][0]}")
            return
        # Pillow is already installed in the user's MIA environment; no new env needed.
        if importlib.util.find_spec('PIL'):
            pack(result, out)
        else:
            from config.paths import CONDA_ROOT
            mia = CONDA_ROOT / 'envs/mia/bin/python'
            if not mia.is_file():
                raise SystemExit('PNG frames rendered. Install Pillow in your current Python to assemble the sheet, then retry with --overwrite.')
            subprocess.run([str(mia), str(Path(__file__).resolve()), '--pack', str(result), str(out)], check=True)
    print(f'Done: {out / "spritesheet.png"}')
    print(f'Godot: Hframes={manifest["columns"]}, Vframes={manifest["rows"]}, frames={manifest["frame_count"]}, FPS={manifest["playback_fps"]:g}')


def pack(manifest_file, out):
    from PIL import Image
    m = json.loads(Path(manifest_file).read_text())
    out = Path(out)
    size = m['size']
    sheet = Image.new('RGBA', (m['columns'] * size, m['rows'] * size), (0, 0, 0, 0))
    for i, name in enumerate(m['files']):
        with Image.open(out / name) as image:
            if image.size != (size, size):
                raise ValueError(f'Unexpected frame size: {name}')
            image = image.convert('RGBA')
            if not image.getchannel('A').getbbox():
                raise ValueError(f'Frame is fully transparent: {name}')
            # Paste without a mask, preserving original alpha exactly.
            sheet.paste(image, ((i % m['columns']) * size, (i // m['columns']) * size))
    sheet.save(out / 'spritesheet.png')
    (out / 'animation.json').write_text(json.dumps(m, indent=2) + '\n')


def worker(config):
    import bpy
    import numpy as np
    from mathutils import Vector

    c = json.loads(Path(config).read_text())
    out = Path(c['output'])
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    fps = c['fps']
    scene.render.fps = max(1, round(fps))
    scene.render.fps_base = scene.render.fps / fps
    if Path(c['model']).suffix.lower() == '.fbx':
        bpy.ops.import_scene.fbx(filepath=c['model'])
    else:
        bpy.ops.import_scene.gltf(filepath=c['model'])
    # FBX may set scene FPS itself; use the requested playback rate.
    scene.render.fps = max(1, round(fps))
    scene.render.fps_base = scene.render.fps / fps
    meshes = [o for o in scene.objects if o.type == 'MESH' and not o.hide_render]
    if not meshes:
        raise RuntimeError('No renderable meshes found in input.')
    # Use assigned actions and active NLA strips, not unrelated orphan actions.
    ranges = []
    for obj in scene.objects:
        ad = obj.animation_data
        if ad:
            if ad.action:
                ranges.append(tuple(ad.action.frame_range))
            for track in ad.nla_tracks:
                if not track.mute:
                    ranges.extend((s.frame_start, s.frame_end) for s in track.strips if not s.mute)
        if obj.type == 'MESH' and obj.data.shape_keys:
            ad = obj.data.shape_keys.animation_data
            if ad and ad.action:
                ranges.append(tuple(ad.action.frame_range))
    if not ranges and (c['start'] is None or c['end'] is None):
        raise RuntimeError('No assigned animation found. For static assets specify --start 1 --end 1.')
    start = c['start'] if c['start'] is not None else math.floor(min(r[0] for r in ranges) + 1e-4)
    end = c['end'] if c['end'] is not None else math.ceil(max(r[1] for r in ranges) - 1e-4)
    if end < start:
        raise RuntimeError(f'Invalid animation range: {start}..{end}')
    count = c['frames'] or (end - start + 1)
    frames = np.linspace(start, end, count).tolist() if count > 1 else [float(start)]
    if c['preview'] and c['preview_frame'] > count:
        raise RuntimeError(f'Preview sample exceeds {count} frames.')
    scene.frame_start, scene.frame_end = start, end
    print(f'Animation: source frames {start}..{end}, {count} samples, {fps:g} FPS', flush=True)
    print(f'Meshes: {len(meshes)}; armatures: {sum(o.type == "ARMATURE" for o in scene.objects)}', flush=True)
    # Remove imported lights/cameras; consistent lighting across assets.
    for obj in list(scene.objects):
        if obj.type in ('LIGHT', 'CAMERA'):
            bpy.data.objects.remove(obj, do_unlink=True)
    degrees = c['angle'] if c['angle'] is not None else {'left':180, 'right':0, 'front':-90, 'back':90}[c['side']]
    if c['angle'] is None:
        degrees += {'left': c['yaw'], 'right': -c['yaw'], 'front': 0, 'back': 0}[c['side']]
    angle, elevation = math.radians(degrees), math.radians(c['elevation'])
    outward = Vector((math.cos(angle)*math.cos(elevation),
                      math.sin(angle)*math.cos(elevation), math.sin(elevation)))
    rotation = (-outward).to_track_quat('-Z', 'Y')
    right = rotation @ Vector((1, 0, 0))
    # Tilt the projection basis as well as the camera to preserve framing.
    up = rotation @ Vector((0, 1, 0))
    # Project evaluated deformed vertices onto camera axes. One global bounding
    # box gives stable registration; no per-frame scaling or centering.
    basis = np.array([list(right), list(up), list(outward)], dtype=np.float64)
    lo, hi = np.full(3, np.inf), np.full(3, -np.inf)

    def set_frame(f):
        integer = math.floor(f)
        scene.frame_set(integer, subframe=f-integer)

    print('Measuring animated geometry for a fixed camera...', flush=True)
    for f in frames:
        set_frame(f)
        deps = bpy.context.evaluated_depsgraph_get()
        for obj in meshes:
            ev = obj.evaluated_get(deps)
            vertices = ev.data.vertices
            if not len(vertices):
                continue
            xyz = np.empty(len(vertices) * 3, dtype=np.float32)
            vertices.foreach_get('co', xyz)
            matrix = np.array(ev.matrix_world, dtype=np.float64)
            projected = xyz.reshape(-1, 3) @ (basis @ matrix[:3, :3]).T + basis @ matrix[:3, 3]
            lo = np.minimum(lo, projected.min(axis=0))
            hi = np.maximum(hi, projected.max(axis=0))
    if not np.isfinite(lo).all() or not np.isfinite(hi).all():
        raise RuntimeError('Could not determine finite animated mesh bounds.')
    width, height, depth = map(float, hi - lo)
    if height <= 1e-8:
        raise RuntimeError('Character has no measurable height.')
    required = max(width, height) / (1 - 2*c['margin'])
    scale = c['ortho_scale'] or required
    if scale < required * (1 - 1e-6):
        raise RuntimeError(f'--ortho-scale too small: needs at least {required:.6g}.')
    center_x = (lo[0] + hi[0]) / 2
    # Anchor lowest point at constant distance above the bottom edge.
    center_z = lo[1] + scale * (0.5 - c['margin'])
    center_depth = (lo[2] + hi[2]) / 2
    center = right * float(center_x) + up * float(center_z) + outward * float(center_depth)
    cam_data = bpy.data.cameras.new('SpriteCamera')
    camera = bpy.data.objects.new('SpriteCamera', cam_data)
    scene.collection.objects.link(camera)
    distance = float(max(3*scale, depth + scale))
    camera.location = center + outward * distance
    camera.rotation_euler = rotation.to_euler()
    cam_data.type = 'ORTHO'
    cam_data.ortho_scale = float(scale)
    cam_data.clip_start = max(0.00001, scale * 0.001)
    cam_data.clip_end = max(100*scale, distance + depth + scale)
    scene.camera = camera

    # Three broad area lights, powers scale with asset size (inverse-square falloff).
    light_target = right * float(center_x) + up * float((lo[1]+hi[1])/2) + outward * float(center_depth)
    def area(name, x, z, d, power, radius, color):
        data = bpy.data.lights.new(name, 'AREA')
        obj = bpy.data.objects.new(name, data)
        scene.collection.objects.link(obj)
        obj.location = light_target + height * (right*x + up*z + outward*d)
        obj.rotation_euler = (light_target - obj.location).to_track_quat('-Z', 'Y').to_euler()
        data.energy = float(power * height**2 * c['light_strength'])
        data.shape = 'DISK'
        data.size = float(radius * height)
        data.color = color
    cinematic = c['lighting'] == 'cinematic'
    if cinematic:
        area('Key', -0.8, 1.0, 1.6, 300, 1.5, (1.0, 0.95, 0.89))
        area('Fill', 1.0, 0.35, 1.4, 95, 1.6, (0.86, 0.93, 1.0))
        area('Rim', 0.25, 0.9, -1.1, 110, 1.3, (1.0, 0.96, 0.9))
    else:
        area('Key', -0.8, 1.0, 1.6, 650, 1.3, (1.0, 0.93, 0.85))
        area('Fill', 1.0, 0.35, 1.4, 330, 1.6, (0.84, 0.91, 1.0))
        area('Rim', 0.25, 0.9, -1.1, 470, 1.0, (1.0, 0.96, 0.9))
    if not scene.world:
        scene.world = bpy.data.worlds.new('SpriteWorld')
    scene.world.use_nodes = True
    bg = scene.world.node_tree.nodes.get('Background')
    if bg:
        bg.inputs['Color'].default_value = (0.25, 0.25, 0.25, 1)
        bg.inputs['Strength'].default_value = (0.25 if cinematic else 0.35) * c['light_strength']

    if c['engine'] == 'eevee':
        try:
            scene.render.engine = 'BLENDER_EEVEE'
        except TypeError:
            scene.render.engine = 'BLENDER_EEVEE_NEXT'
        if hasattr(scene, 'eevee') and hasattr(scene.eevee, 'taa_render_samples'):
            scene.eevee.taa_render_samples = c['samples']
    else:
        scene.render.engine = 'CYCLES'
        scene.cycles.samples = c['samples']
        scene.cycles.use_denoising = True
        scene.cycles.device = 'CPU'
        if c['device'] != 'cpu':
            prefs = bpy.context.preferences.addons['cycles'].preferences
            modes = ['OPTIX', 'CUDA'] if c['device'] == 'auto' else [c['device'].upper()]
            for mode in modes:
                try:
                    prefs.compute_device_type = mode
                    prefs.refresh_devices()
                    gpus = [d for d in prefs.devices if d.type == mode]
                    if gpus:
                        for d in prefs.devices:
                            d.use = d in gpus
                        scene.cycles.device = 'GPU'
                        print(f'Cycles {mode}: {", ".join(d.name for d in gpus)}', flush=True)
                        break
                except (TypeError, RuntimeError) as error:
                    print(f'Cycles {mode}: {error}', flush=True)
            if scene.cycles.device == 'CPU' and c['device'] != 'auto':
                raise RuntimeError(f'No usable {c["device"]} GPU found.')
        print(f'Cycles device: {scene.cycles.device}', flush=True)
    scene.render.resolution_x = scene.render.resolution_y = c['size']
    scene.render.resolution_percentage = 100
    scene.render.pixel_aspect_x = scene.render.pixel_aspect_y = 1
    scene.render.film_transparent = True
    scene.render.image_settings.file_format = 'PNG'
    scene.render.image_settings.color_mode = 'RGBA'
    scene.render.image_settings.color_depth = '8'
    scene.render.image_settings.compression = 15
    scene.render.use_file_extension = True
    if hasattr(scene.render, 'use_motion_blur'):
        scene.render.use_motion_blur = False
    scene.view_settings.view_transform = 'AgX'
    scene.view_settings.exposure = c['exposure'] if c['exposure'] is not None else (-0.7 if cinematic else 0.0)
    print(f"Lighting: {c['lighting']}; exposure={scene.view_settings.exposure:g}; strength={c['light_strength']:g}", flush=True)
    print(f'Camera: {degrees:g} degrees, elevation={c["elevation"]:g}; ortho scale={scale:.6g}; lowest point at {(1-c["margin"])*c["size"]:.1f}px', flush=True)
    # Diagnose imported materials without modifying their original PBR settings.
    for mat in {slot.material for obj in meshes for slot in obj.material_slots if slot.material}:
        if mat.use_nodes and mat.node_tree:
            for node in mat.node_tree.nodes:
                if node.type == 'BSDF_PRINCIPLED':
                    base = node.inputs.get('Base Color')
                    if base and base.is_linked:
                        src = base.links[0].from_node
                        print(f'Material {mat.name}: Base Color linked to {src.name}', flush=True)
                    elif base:
                        print(f'Material {mat.name}: WARNING: unlinked Base Color {tuple(round(v, 3) for v in base.default_value)}', flush=True)
    missing = [im.filepath for im in bpy.data.images if im.source == 'FILE' and not im.packed_file and not Path(bpy.path.abspath(im.filepath)).is_file()]
    if missing:
        print('WARNING: possible missing textures: ' + ', '.join(missing), flush=True)
    if c['save_blend']:
        set_frame(frames[0])
        bpy.ops.file.pack_all()
        scene.render.filepath = str(out / 'frames' / 'frame_')
        bpy.ops.wm.save_as_mainfile(filepath=str(out / ('preview_scene.blend' if c['preview'] else 'render_scene.blend')))
    files = []
    selected = [(c['preview_frame'], frames[c['preview_frame']-1])] if c['preview'] else list(enumerate(frames, 1))
    for index, f in selected:
        set_frame(f)
        name = f'preview_{index:04d}.png' if c['preview'] else f'frames/frame_{index:04d}.png'
        dest = out / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        scene.render.filepath = str(dest)
        print(f'Rendering {index}/{count} (source {f:.3f}) -> {name}', flush=True)
        bpy.ops.render.render(write_still=True)
        if not dest.is_file() or dest.stat().st_size == 0:
            raise RuntimeError(f'Failed to write {dest}')
        files.append(name)
    cols = min(count, c['columns'])
    manifest = dict(input=c['model'], files=files, size=c['size'], frame_count=count,
                    columns=cols, rows=math.ceil(count/cols), source_start=start, source_end=end,
                    source_fps=fps, source_frames=frames, playback_fps=fps*count/(end-start+1),
                    camera_angle=degrees, camera_elevation=c['elevation'], ortho_scale=float(scale),
                    lighting=c['lighting'], exposure=scene.view_settings.exposure, light_strength=c['light_strength'],
                    anchor_px=[c['size']/2, c['size']*(1-c['margin'])],
                    engine=c['engine'], preview=c['preview'])
    Path(c['result']).write_text(json.dumps(manifest, indent=2))


if __name__ == '__main__':
    try:
        if '--' in sys.argv and sys.argv[sys.argv.index('--')+1:][:1] == ['--worker']:
            worker(sys.argv[sys.argv.index('--')+2])
        elif sys.argv[1:2] == ['--pack']:
            pack(sys.argv[2], sys.argv[3])
        else:
            main()
    except subprocess.CalledProcessError as error:
        sys.exit(f'Subprocess failed (exit {error.returncode}). See the log above.')
