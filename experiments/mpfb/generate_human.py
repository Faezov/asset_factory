#!/usr/bin/env python3
"""Create an MPFB human with baked Mixamo clips; export editable BLEND or clean GLB.

Requires Blender with MPFB installed and enabled, plus the relevant asset packs.
Use --base to reuse an existing unanimated MPFB character instead.
GLB export freezes fitted body masks and verifies clip names, skins and playback.
Use --export-only --base FILE --clips NAME ... to convert an existing baked character.
"""
import argparse
import importlib
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import struct
import sys
import tempfile


def absolute(p):
    return Path(p).expanduser().resolve()


def unit(s):
    x = float(s)
    if not 0 <= x <= 1:
        raise argparse.ArgumentTypeError('Expected a normalized slider value in [0, 1]')
    return x


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--base', type=absolute, help='Existing unanimated, dressed MPFB .blend')
    p.add_argument('--gender', choices=['male', 'female'])
    for name in ('age', 'muscle', 'weight', 'height'):
        p.add_argument('--' + name, type=unit, help='MPFB slider, 0 to 1 (not years or physical units)')
    p.add_argument('--skin', help='Installed skin .mhmat name, or absolute path')
    p.add_argument('--clothes', nargs='+', default=[], help='Installed .mhclo names or paths')
    p.add_argument('--hair', help='Installed hair .mhclo name or path')
    p.add_argument('--animations', '--animation', nargs='+', type=absolute,
                   help='Mixamo FBX files; each filename stem becomes a clip name')
    p.add_argument('--export-only', action='store_true', help='Export an existing baked MPFB .blend without retargeting')
    p.add_argument('--clips', nargs='+', help='Exact action names to export with --export-only')
    p.add_argument('--keep-blend', action='store_true', help='Keep editable companion .blend when building GLB')
    p.add_argument('--preview', help='Clip to activate on opening the blend (default: first)')
    p.add_argument('--fps', type=int, default=30)
    p.add_argument('--blender', default=os.environ.get('BLENDER_BIN', 'blender'))
    p.add_argument('--overwrite', action='store_true')
    p.add_argument('-o', '--output', type=absolute, required=True)
    a = p.parse_args()
    if a.base and (not a.base.is_file() or a.base.suffix.lower() != '.blend'):
        p.error('--base must be an existing .blend file')
    if a.base and (a.gender is not None or any(getattr(a,k) is not None for k in ('age','muscle','weight','height','skin','hair')) or a.clothes):
        p.error('--base preserves your existing character; do not combine with creation options')
    is_glb = a.output.suffix.lower() == '.glb'
    if a.output.suffix.lower() not in ('.blend', '.glb'):
        p.error('Output must be .blend or .glb')
    if a.export_only:
        if not a.base or not is_glb or not a.clips or a.animations or a.keep_blend or a.preview:
            p.error('--export-only requires --base, --clips and .glb output; no --animations, --preview or --keep-blend')
    elif not a.animations or a.clips:
        p.error('Supply --animations for a build; --clips is for --export-only')
    if a.keep_blend and not is_glb:
        p.error('--keep-blend requires GLB output')
    companion = a.output.with_suffix('.blend') if a.keep_blend else None
    if companion and (companion == a.base or (companion.exists() and not a.overwrite)):
        p.error('Companion .blend would overwrite an existing file; choose a different output or use --overwrite (never the source)')
    if a.output == a.base:
        p.error('Output must differ from the source .blend')
    if a.output.exists() and not a.overwrite:
        p.error('Output exists; choose another name or use --overwrite')
    if a.fps < 1 or a.fps > 120:
        p.error('--fps must be between 1 and 120')
    names = a.clips if a.export_only else [x.stem for x in a.animations]
    if len(set(names)) != len(names):
        p.error('Animation filename stems must be unique')
    if a.preview and a.preview not in names:
        p.error('--preview must match an animation filename stem')
    for f in a.animations or []:
        if not f.is_file() or f.suffix.lower() != '.fbx':
            p.error(f'Missing or invalid FBX: {f}')
    exe = shutil.which(a.blender)
    if not exe:
        p.error('Blender not found; supply --blender /path/to/blender')
    a.output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='.human_build_', dir=a.output.parent) as tmp:
        staged = Path(tmp) / 'human.blend'
        cfg = Path(tmp) / 'config.json'
        report = Path(tmp) / 'report.json'
        c = vars(a).copy()
        c.update(base=str(a.base) if a.base else None, animations=[str(f) for f in a.animations or []],
                 output=str(staged), report=str(report))
        cfg.write_text(json.dumps(c))
        script = str(Path(__file__).resolve())
        def run(mode, base=None):
            cmd = [exe, '--background']
            if base:
                cmd.append(str(base))
            cmd += ['--python-exit-code','1','--python',script,'--',mode,str(cfg)]
            subprocess.run(cmd, check=True)
        if not a.export_only:
            run('--worker', a.base)
            if not staged.is_file() or not report.is_file():
                raise RuntimeError('No verified result was written')
            result = json.loads(report.read_text())
            if not result.get('verified'):
                raise RuntimeError('Build verification failed')
        else:
            result = {}
        final = staged
        if is_glb:
            export_source = a.base if a.export_only else staged
            final = Path(tmp) / 'human.glb'
            export_report = Path(tmp) / 'export.json'
            verify_report = Path(tmp) / 'verify.json'
            c.update(glb=str(final), clip_names=names, export_report=str(export_report), verify_report=str(verify_report))
            cfg.write_text(json.dumps(c))
            run('--export-worker', export_source)
            if not final.is_file() or not export_report.is_file():
                raise RuntimeError('GLB export failed')
            metadata = json.loads(export_report.read_text())
            result['glb'] = audit_glb(final, metadata)
            run('--verify-worker')
            if not verify_report.is_file():
                raise RuntimeError('Round-trip verification did not finish')
            result['roundtrip'] = json.loads(verify_report.read_text())
            if not result['roundtrip'].get('verified'):
                raise RuntimeError('GLB round-trip verification failed')
        if a.output.exists() and not a.overwrite:
            raise FileExistsError(a.output)
        if companion and companion.exists() and not a.overwrite:
            raise FileExistsError(companion)
        if companion:
            os.replace(staged, companion)
        os.replace(final, a.output)
    print('\n=== Human build complete ===')
    print(json.dumps(result, indent=2))
    print(f'Saved: {a.output}')
    if companion:
        print(f'Editable source: {companion}')
    if not is_glb:
        print(f'Open: blender "{a.output}"')


def map_mixamo_explicit(source, target):
    """Map source FBX to target explicitly; ignore source-only end/helper bones."""
    if source == target:
        raise RuntimeError('Source and target must be different armatures')
    def index(rig):
        result = {}
        for bone in rig.pose.bones:
            prefix, sep, name = bone.name.partition(':')
            if not sep or 'mixamo' not in prefix.lower():
                continue
            if name in result:
                raise RuntimeError(f'Ambiguous Mixamo bone: {rig.name}/{name}')
            result[name] = bone
        return result
    src, dst = index(source), index(target)
    if len(dst) != len(target.pose.bones):
        raise RuntimeError('Target includes non-Mixamo bones')
    missing = sorted(set(dst) - set(src))
    if missing or 'Hips' not in dst:
        raise RuntimeError(f'Missing Mixamo target joints or Hips: {missing}')
    if any(b.constraints for b in target.pose.bones):
        raise RuntimeError('Target already has constraints')
    for name, bone in dst.items():
        con = bone.constraints.new('COPY_ROTATION')
        con.target = source
        con.subtarget = src[name].name
        con.owner_space = con.target_space = 'WORLD'
        con.mix_mode = 'REPLACE'
    hips = dst['Hips'].constraints.new('COPY_LOCATION')
    hips.target = source
    hips.subtarget = src['Hips'].name
    hips.owner_space = hips.target_space = 'WORLD'


def worker(config):
    import bpy
    c = json.loads(Path(config).read_text())
    pkg = next((a.module for a in bpy.context.preferences.addons if a.module.split('.')[-1]=='mpfb'), None)
    if not pkg:
        raise RuntimeError('MPFB must be installed and enabled; run install_mpfb.py first')
    Human = importlib.import_module(pkg + '.services.humanservice').HumanService
    Targets = importlib.import_module(pkg + '.services.targetservice').TargetService
    Assets = importlib.import_module(pkg + '.services.assetservice').AssetService
    scene = bpy.context.scene
    scene.render.fps = c['fps']
    scene.render.fps_base = 1.0

    def activate(obj):
        if bpy.context.object and bpy.context.object.mode != 'OBJECT':
            bpy.ops.object.mode_set(mode='OBJECT')
        bpy.ops.object.select_all(action='DESELECT')
        obj.hide_set(False)
        obj.select_set(True)
        bpy.context.view_layer.objects.active = obj

    def asset(name, subdir, ext):
        p = Path(name).expanduser()
        if p.is_file():
            return str(p.resolve())
        if not name.lower().endswith(ext):
            name += ext
        path = Assets.find_asset_absolute_path(name, asset_subdir=subdir)
        if not path or not Path(path).is_file():
            raise RuntimeError(f'Asset not found: {subdir}/{name}')
        return str(path)

    if c['base']:
        rigs = [o for o in scene.objects if o.type == 'ARMATURE']
        if len(rigs) != 1:
            raise RuntimeError('Base must contain exactly one MPFB armature')
        target = rigs[0]
        body = bpy.data.objects.get('Human')
        if not body or body not in list(scene.objects):
            raise RuntimeError('Expected MPFB base mesh named Human')
    else:
        # Avoid factory reset: it can disable the installed extension.
        if bpy.context.object and bpy.context.object.mode != 'OBJECT':
            bpy.ops.object.mode_set(mode='OBJECT')
        for o in list(scene.objects):
            bpy.data.objects.remove(o, do_unlink=True)
        gender = c['gender'] or 'male'
        macro = Targets.get_default_macro_info_dict()
        macro['gender'] = 1.0 if gender == 'male' else 0.0
        for k in ('age','muscle','weight','height'):
            if c[k] is not None:
                if k not in macro:
                    raise RuntimeError(f'Installed MPFB has no {k} macro slider')
                macro[k] = c[k]
        body = Human.create_human(macro_detail_dict=macro)
        target = Human.add_builtin_rig(body, 'mixamo')
        if not target:
            raise RuntimeError('Unable to add MPFB Mixamo rig')
        skin = c['skin'] or f'young_caucasian_{gender}.mhmat'
        Human.set_character_skin(asset(skin,'skins','.mhmat'), body, skin_type='GAMEENGINE')
        for name in c['clothes']:
            cloth = Human.add_mhclo_asset(asset(name,'clothes','.mhclo'),body,
                                          subdiv_levels=0,material_type='GAMEENGINE')
            if not cloth or not any(m.type=='ARMATURE' and m.object==target for m in cloth.modifiers):
                raise RuntimeError(f'Clothing not bound to character: {name}')
            print('Equipped:', cloth.name, flush=True)
        if c['hair']:
            hair = Human.add_mhclo_asset(asset(c['hair'],'hair','.mhclo'),body,
                                         asset_type='Hair',subdiv_levels=0,material_type='GAMEENGINE')
            if not hair:
                raise RuntimeError('Hair import failed')

    if target.animation_data and (target.animation_data.action or len(target.animation_data.nla_tracks)):
        raise RuntimeError('Use an unanimated base, e.g. mpfb_male_dressed.blend')
    if any(b.constraints for b in target.pose.bones) or target.constraints:
        raise RuntimeError('Base skeleton already has constraints; use a clean Mixamo rig')
    if not any(m.type=='ARMATURE' and m.object==target for m in body.modifiers):
        raise RuntimeError('Body is not bound to the target skeleton')
    target.data.pose_position = 'POSE'
    original_object = target.matrix_basis.copy()
    initial_pose = {b.name:b.matrix_basis.copy() for b in target.pose.bones}
    initial_modes = {b.name:b.rotation_mode for b in target.pose.bones}
    print(f'Body: {body.name}; vertices: {len(body.data.vertices)}; bones: {len(target.data.bones)}',flush=True)
    clips = []
    tol = 1e-4

    def snapshot(frame):
        scene.frame_set(frame)
        bpy.context.view_layer.update()
        ev = target.evaluated_get(bpy.context.evaluated_depsgraph_get())
        return {b.name:(ev.matrix_world @ b.matrix).copy() for b in ev.pose.bones}

    def maxdiff(x,y):
        return max(abs(x[n][i][j]-y[n][i][j]) for n in x for i in range(4) for j in range(4))

    def reset_target():
        target.animation_data_clear()
        target.matrix_basis = original_object
        for b in target.pose.bones:
            b.rotation_mode = initial_modes[b.name]
            b.matrix_basis = initial_pose[b.name]
        bpy.context.view_layer.update()

    def bind_action(action, slot):
        ad = target.animation_data_create()
        ad.action = action
        if slot is not None:
            ad.action_slot = slot

    for filename in c['animations']:
        name = Path(filename).stem
        print('\n=== Baking:', name, '===', flush=True)
        reset_target()
        activate(target)
        before_objects = set(scene.objects)
        before_actions = set(bpy.data.actions)
        bpy.ops.import_scene.fbx(filepath=filename,automatic_bone_orientation=True,use_custom_props=False)
        imported = [o for o in scene.objects if o not in before_objects]
        sources = [o for o in imported if o.type=='ARMATURE']
        if len(sources) != 1:
            raise RuntimeError(f'{name}: expected exactly one Mixamo source armature')
        source = sources[0]
        if not source.animation_data or not source.animation_data.action:
            raise RuntimeError(f'{name}: source has no active action')
        src_action = source.animation_data.action
        start,end = map(float,src_action.frame_range)
        start,end = math.floor(start), math.ceil(end)
        if end<=start:
            raise RuntimeError(f'{name}: animation has no duration')
        frames = range(start,end+1)
        scene.frame_start,scene.frame_end = start,end
        scene.frame_set(start)
        activate(target)
        # MPFB's operator guesses the mapping direction from base-mesh metadata
        # and the active object. Wrapped meshes lack that metadata. Specify
        # both rigs directly instead, using the same constraint types.
        map_mixamo_explicit(source, target)
        bpy.context.view_layer.update()
        print(f'Retarget: {source.name} -> {target.name} ({len(target.pose.bones)} bones)', flush=True)
        missing = [b.name for b in target.pose.bones if not any(
            con.type=='COPY_ROTATION' and con.target==source and con.subtarget in source.data.bones
            for con in b.constraints)]
        if missing:
            raise RuntimeError(f'{name}: unmapped target bones: {missing}')
        before = {f:snapshot(f) for f in frames}
        motion = max(maxdiff(before[start],before[f]) for f in frames)
        if motion < 1e-6:
            raise RuntimeError(f'{name}: mapped animation is static')
        activate(target)
        result = bpy.ops.nla.bake(frame_start=start,frame_end=end,step=1,
            only_selected=False,visual_keying=True,clear_constraints=True,
            use_current_action=False,bake_types={'POSE','OBJECT'})
        if 'FINISHED' not in result or not target.animation_data or not target.animation_data.action:
            raise RuntimeError(f'{name}: bake failed')
        action = target.animation_data.action
        if action == src_action:
            raise RuntimeError('Unexpected source action on target')
        slot = target.animation_data.action_slot
        if any(b.constraints for b in target.pose.bones):
            raise RuntimeError('Baked rig still contains constraints')
        action.use_fake_user = True
        # Delete only objects imported for this particular clip.
        for o in imported:
            if o.name in bpy.data.objects:
                bpy.data.objects.remove(o,do_unlink=True)
        for a in list(bpy.data.actions):
            if a not in before_actions and a != action:
                a.use_fake_user = False
                if a.users == 0:
                    bpy.data.actions.remove(a)
        # Names are deterministic even if an imported FBX used the desired name.
        existing = bpy.data.actions.get(name)
        if existing and existing != action:
            raise RuntimeError(f'Action name collision: {name}; choose a unique filename stem')
        action.name = name
        error = max(maxdiff(before[f],snapshot(f)) for f in frames)
        if not math.isfinite(error) or error >= tol:
            raise RuntimeError(f'{name}: bake differs from mapped animation: {error}')
        clips.append(dict(action=action,slot=slot,name=name,start=start,end=end,error=error,motion=motion,expected=before))
        print(f'PASS: {name}, {end-start+1} frames, {len(target.data.bones)} mapped bones, max error={error:.8g}',flush=True)

    # Reassign and verify that each saved action is still independently playable.
    # Keep actions as datablocks with fake users; no NLA blending or duplicate rigs.
    for clip in clips:
        reset_target()
        bind_action(clip['action'],clip['slot'])
        error = max(maxdiff(clip['expected'][f],snapshot(f)) for f in range(clip['start'],clip['end']+1))
        if not math.isfinite(error) or error >= tol:
            raise RuntimeError(f"{clip['name']}: pose differs after independent action reassignment: {error}")
    preview = next(x for x in clips if x['name']==(c['preview'] or clips[0]['name']))
    reset_target()
    bind_action(preview['action'],preview['slot'])
    scene.frame_start,scene.frame_end = preview['start'],preview['end']
    scene.frame_set(preview['start'])
    if len([o for o in scene.objects if o.type=='ARMATURE']) != 1:
        raise RuntimeError('Unexpected extra armature remaining')
    activate(target)
    # Pack textures, but retain editable MPFB shape keys and body masks in .blend.
    bpy.ops.file.pack_all()
    result = bpy.ops.wm.save_as_mainfile(filepath=c['output'],relative_remap=False)
    if 'FINISHED' not in result:
        raise RuntimeError('Saving failed')
    Path(c['report']).write_text(json.dumps(dict(verified=True,bones=len(target.data.bones),fps=c['fps'],
        preview=preview['name'],clips=[{k:v for k,v in clip.items() if k not in ('action','slot','expected')} for clip in clips])))


def audit_glb(path, meta):
    """Check the actual binary GLB, rather than trusting the exporter status."""
    with path.open('rb') as f:
        magic, version, length = struct.unpack('<4sII', f.read(12))
        size, kind = struct.unpack('<I4s', f.read(8))
        if magic != b'glTF' or version != 2 or length != path.stat().st_size or kind != b'JSON' or size > length - 20:
            raise RuntimeError('Invalid GLB container')
        doc = json.loads(f.read(size))
    nodes = doc.get('nodes', [])
    skins = doc.get('skins', [])
    meshes = doc.get('meshes', [])
    accessors = doc.get('accessors', [])
    mesh_nodes = [n for n in nodes if 'mesh' in n]
    if len(mesh_nodes) != meta['mesh_count'] or not skins:
        raise RuntimeError('GLB lost mesh parts or skeleton')
    joint_names = {nodes[i].get('name') for skin in skins for i in skin['joints']}
    if set(meta['bones']) - joint_names:
        raise RuntimeError(f"GLB lost bones: {sorted(set(meta['bones']) - joint_names)}")
    triangles = 0
    for n in mesh_nodes:
        if 'skin' not in n:
            raise RuntimeError(f"Unskinned mesh node: {n.get('name')}")
        for prim in meshes[n['mesh']]['primitives']:
            attrs = prim['attributes']
            if not {'POSITION', 'JOINTS_0', 'WEIGHTS_0'} <= set(attrs):
                raise RuntimeError('GLB primitive lost skin weights')
            if prim.get('mode', 4) == 4:
                triangles += accessors[prim.get('indices', attrs['POSITION'])]['count'] // 3
            if prim.get('targets'):
                raise RuntimeError('Unexpected morph target in frozen GLB')
    if not triangles:
        raise RuntimeError('GLB contains no triangles')
    images = doc.get('images', [])
    if meta['textured'] and not images:
        raise RuntimeError('GLB lost all textures')
    if any('uri' in im and not im['uri'].startswith('data:') for im in images):
        raise RuntimeError('GLB references external texture files')
    if any('uri' in b and not b['uri'].startswith('data:') for b in doc.get('buffers', [])):
        raise RuntimeError('GLB references external geometry buffers')
    clips = doc.get('animations', [])
    names = [a.get('name') for a in clips]
    if sorted(names) != sorted(meta['clips']):
        raise RuntimeError(f'Unexpected GLB clips: {names}; expected {list(meta["clips"])}')
    durations = {}
    joints = {i for skin in skins for i in skin['joints']}
    for a in clips:
        name = a['name']
        if not any(ch['target'].get('node') in joints for ch in a['channels']):
            raise RuntimeError(f'{name}: no skeletal animation channels')
        times = [accessors[s['input']] for s in a['samplers']]
        start = min(t['min'][0] for t in times)
        end = max(t['max'][0] for t in times)
        duration = end - start
        if duration <= 0 or abs(duration - meta['clips'][name]['duration']) > 1.1 / meta['fps']:
            raise RuntimeError(f'{name}: exported duration differs: {duration:.5f}s')
        durations[name] = round(duration, 6)
    return dict(meshes=len(mesh_nodes), skins=len(skins), bones=len(joint_names), triangles=triangles,
                materials=len(doc.get('materials', [])), embedded_images=len(images), clips=durations)


def character_parts(bpy):
    scene = bpy.context.scene
    rigs = [o for o in scene.objects if o.type == 'ARMATURE']
    if len(rigs) != 1:
        raise RuntimeError(f'Expected exactly one armature; found {len(rigs)}')
    rig = rigs[0]
    parts = [o for o in scene.objects if o.type == 'MESH' and len(o.data.polygons)]
    if not parts:
        raise RuntimeError('No character meshes found')
    for o in parts:
        mods = [m for m in o.modifiers if m.type == 'ARMATURE']
        if len(mods) != 1 or mods[0].object != rig or not mods[0].show_viewport:
            raise RuntimeError(f'{o.name}: expected one enabled armature binding to {rig.name}')
    return rig, parts


def check_weights(rig, parts):
    names = {b.name for b in rig.data.bones if b.use_deform}
    for o in parts:
        ids = {g.index for g in o.vertex_groups if g.name in names}
        unweighted = sum(not any(g.group in ids and g.weight > 1e-8 for g in v.groups) for v in o.data.vertices)
        if unweighted:
            raise RuntimeError(f'{o.name}: {unweighted} unweighted exported vertices')
        if not len(o.data.vertices):
            raise RuntimeError(f'{o.name}: empty mesh')


def evaluated_coords(bpy, obj):
    import numpy as np
    ev = obj.evaluated_get(bpy.context.evaluated_depsgraph_get())
    mesh = ev.data
    coords = np.empty(len(mesh.vertices) * 3, dtype=np.float32)
    mesh.vertices.foreach_get('co', coords)
    mat = np.asarray(ev.matrix_world, dtype=np.float64)
    world = coords.reshape(-1, 3) @ mat[:3, :3].T + mat[:3, 3]
    if not len(world) or not np.isfinite(world).all():
        raise RuntimeError(f'{obj.name}: empty or nonfinite evaluated geometry')
    return world


def bind_clip(rig, action, slot=None):
    ad = rig.animation_data_create()
    ad.action = action
    if slot is None:
        slots = [s for s in action.slots if s.target_id_type == 'OBJECT']
        if len(slots) != 1:
            raise RuntimeError(f'{action.name}: expected one object animation slot, found {len(slots)}')
        slot = slots[0]
    ad.action_slot = slot
    return ad


def sample_clip(bpy, rig, parts, action, slot=None):
    import numpy as np
    scene = bpy.context.scene
    bind_clip(rig, action, slot)
    lo, hi = map(float, action.frame_range)
    if hi <= lo:
        raise RuntimeError(f'{action.name}: no animation duration')
    samples = []
    for t in (0, .25, .5, .75, 1):
        f = lo + (hi-lo)*t
        scene.frame_set(math.floor(f), subframe=f-math.floor(f))
        bpy.context.view_layer.update()
        samples.append([evaluated_coords(bpy, o) for o in parts])
    motion = max(float(np.max(np.linalg.norm(x-y, axis=1)))
                 for sample in samples[1:] for x,y in zip(samples[0],sample))
    if not math.isfinite(motion) or motion < 1e-6:
        raise RuntimeError(f'{action.name}: no evaluated mesh movement')
    return samples, motion, (hi-lo) / (scene.render.fps/scene.render.fps_base)


def export_worker(config):
    import bpy
    import numpy as np
    c = json.loads(Path(config).read_text())
    scene = bpy.context.scene
    rig, parts = character_parts(bpy)
    if rig.constraints or any(b.constraints for b in rig.pose.bones):
        raise RuntimeError('Bake the character before GLB export; constraints remain')
    if rig.animation_data and len(rig.animation_data.nla_tracks):
        raise RuntimeError('Expected independent baked actions, not existing NLA tracks')
    actions = {name:bpy.data.actions.get(name) for name in c['clip_names']}
    if any(a is None for a in actions.values()):
        raise RuntimeError(f'Missing actions: {[n for n,a in actions.items() if a is None]}')
    rig.data.pose_position = 'POSE'
    rig.hide_set(False)
    for o in parts:
        o.hide_set(False)
        # Body masks are evaluated in the viewport; retain the visible outfit.
        if o.hide_viewport or o.hide_render:
            raise RuntimeError(f'{o.name}: hidden mesh; export a single visible outfit')
    # Save original sampled positions before changing the export copy.
    reference = {name:sample_clip(bpy,rig,parts,a) for name,a in actions.items()}
    rig.data.pose_position = 'REST'
    bpy.context.view_layer.update()
    # Collapse static MPFB morphs and helper/clothing masks while preserving the
    # armature and deform groups. Do this only in the disposable export process.
    for obj in parts:
        arm = next(m for m in obj.modifiers if m.type == 'ARMATURE')
        expected = evaluated_coords(bpy, obj)
        group_names = [g.name for g in obj.vertex_groups]
        old_count = len(obj.data.vertices)
        arm.show_viewport = False
        bpy.context.view_layer.update()
        deps = bpy.context.evaluated_depsgraph_get()
        mesh = bpy.data.meshes.new_from_object(obj.evaluated_get(deps), preserve_all_data_layers=True, depsgraph=deps)
        if mesh.shape_keys:
            raise RuntimeError(f'{obj.name}: static mesh evaluation did not collapse shape keys')
        if not len(mesh.polygons):
            raise RuntimeError(f'{obj.name}: masks removed all polygons')
        for mod in list(obj.modifiers):
            if mod != arm:
                obj.modifiers.remove(mod)
        obj.data = mesh
        if [g.name for g in obj.vertex_groups] != group_names:
            raise RuntimeError(f'{obj.name}: mesh evaluation changed vertex group indices')
        arm.show_viewport = True
        bpy.context.view_layer.update()
        actual = evaluated_coords(bpy, obj)
        if expected.shape != actual.shape or not np.allclose(expected, actual, atol=1e-5, rtol=1e-5):
            raise RuntimeError(f'{obj.name}: rest geometry changed while freezing masks')
        print(f'Frozen {obj.name}: {old_count:,} -> {len(mesh.vertices):,} vertices',flush=True)
    check_weights(rig, parts)
    rig.data.pose_position = 'POSE'
    metadata = {}
    for name,a in actions.items():
        samples, motion, duration = sample_clip(bpy,rig,parts,a)
        original = reference[name][0]
        for old,new in zip(original,samples):
            for x,y in zip(old,new):
                if x.shape != y.shape or not np.allclose(x,y,atol=1e-5,rtol=1e-5):
                    raise RuntimeError(f'{name}: frozen outfit no longer matches original deformation')
        metadata[name] = dict(duration=duration,motion=motion)
        print(f'PASS: {name}: frozen outfit matches sampled poses',flush=True)
    # Remove stale FBX actions and any other clips from the disposable copy.
    keep = set(actions.values())
    for a in list(bpy.data.actions):
        if a not in keep:
            bpy.data.actions.remove(a,do_unlink=True)
    bind_clip(rig, next(iter(actions.values())))
    scene.frame_set(math.floor(rig.animation_data.action.frame_range[0]))
    bpy.ops.object.select_all(action='DESELECT')
    for o in [rig]+parts:
        o.select_set(True)
    bpy.context.view_layer.objects.active = rig
    bpy.ops.file.pack_all()
    textured = any(mat and mat.use_nodes and any(n.type=='TEX_IMAGE' and n.image for n in mat.node_tree.nodes)
                   for o in parts for mat in o.data.materials)
    opts = dict(filepath=c['glb'],export_format='GLB',use_selection=True,
        export_apply=False,export_animations=True,export_animation_mode='ACTIONS',
        export_anim_single_armature=True,export_frame_range=False,export_frame_step=1,
        export_force_sampling=True,export_anim_slide_to_zero=True,export_skins=True,
        export_def_bones=False,export_morph=False,export_materials='EXPORT',
        export_texcoords=True,export_normals=True,export_cameras=False,export_lights=False,
        export_influence_nb=4,export_all_influences=False)
    if 'FINISHED' not in bpy.ops.export_scene.gltf(**opts):
        raise RuntimeError('GLB exporter failed')
    Path(c['export_report']).write_text(json.dumps(dict(mesh_count=len(parts),bones=[b.name for b in rig.data.bones],
        fps=scene.render.fps/scene.render.fps_base,clips=metadata,textured=textured)))


def verify_worker(config):
    import bpy
    c = json.loads(Path(config).read_text())
    meta = json.loads(Path(c['export_report']).read_text())
    # Fresh process, no saved scene or source armature to hide export defects.
    for o in list(bpy.context.scene.objects):
        bpy.data.objects.remove(o,do_unlink=True)
    for a in list(bpy.data.actions):
        bpy.data.actions.remove(a,do_unlink=True)
    scene = bpy.context.scene
    scene.render.fps = int(round(meta['fps']))
    scene.render.fps_base = scene.render.fps / meta['fps']
    if 'FINISHED' not in bpy.ops.import_scene.gltf(filepath=c['glb'],disable_bone_shape=True):
        raise RuntimeError('GLB reimport failed')
    rig, parts = character_parts(bpy)
    if len(parts) != meta['mesh_count'] or set(b.name for b in rig.data.bones) != set(meta['bones']):
        raise RuntimeError('Reimport changed mesh or bone inventory')
    check_weights(rig,parts)
    ad = rig.animation_data
    if not ad:
        raise RuntimeError('Reimport lost animation data')
    # Imported glTF animations may be stashed in NLA tracks. Capture their slots
    # before clearing the tracks, then activate the clips individually.
    found = {}
    for track in ad.nla_tracks:
        for strip in track.strips:
            if strip.action:
                for name in (strip.action.name,track.name,strip.name):
                    if name in meta['clips']:
                        found[name] = (strip.action,strip.action_slot)
    for name in meta['clips']:
        if name not in found:
            a = bpy.data.actions.get(name)
            if a:
                found[name] = (a,None)
    if set(found) != set(meta['clips']):
        raise RuntimeError(f'Could not locate reimported clips: {sorted(set(meta["clips"])-set(found))}')
    for a,slot in found.values():
        a.use_fake_user = True
    for track in list(ad.nla_tracks):
        ad.nla_tracks.remove(track)
    results = {}
    for name,(action,slot) in found.items():
        _, motion, duration = sample_clip(bpy,rig,parts,action,slot)
        expected = meta['clips'][name]
        if abs(duration-expected['duration']) > 1.1/meta['fps']:
            raise RuntimeError(f'{name}: round-trip duration mismatch')
        # Weight truncation and vertex splitting can cause small changes; reject
        # large motion loss/gain rather than claiming identical vertex topology.
        if abs(motion-expected['motion']) > max(0.01,0.2*expected['motion']):
            raise RuntimeError(f'{name}: round-trip mesh motion mismatch ({motion} vs {expected["motion"]})')
        results[name] = dict(duration=duration,motion=motion)
        print(f'PASS: reimported {name}, {duration:.3f}s, mesh motion={motion:.6f}',flush=True)
    Path(c['verify_report']).write_text(json.dumps(dict(verified=True,mesh_count=len(parts),bones=len(rig.data.bones),clips=results)))


if __name__=='__main__':
    args = sys.argv[sys.argv.index('--')+1:] if '--' in sys.argv else []
    workers = {'--worker':worker,'--export-worker':export_worker,'--verify-worker':verify_worker}
    if args and args[0] in workers:
        workers[args[0]](args[1])
    else:
        try:
            main()
        except (RuntimeError, OSError, ValueError, subprocess.CalledProcessError) as e:
            sys.exit(f'Build failed: {e}. Source and previous output untouched.')
