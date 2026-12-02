#!/usr/bin/env python3
"""Split a verified animated humanoid .blend into five skinned equipment slots.

Run with ordinary Python. Blender performs the split and checks every vertex
in rest pose and five animation samples. Source .blend is never overwritten.
This is a prototype for the Asset Factory's single-mesh Mixamo-style T-pose.
"""
import argparse
import json
import math
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys
import tempfile

SLOTS = ('Head', 'Torso', 'Hands', 'Legs', 'Feet')


def classify(points, bones, waist=.5, neck=.5):
    """Classify face centers in armature-rest coordinates; no geometry edits."""
    import numpy as np

    def unit(x):
        length = np.linalg.norm(x)
        if length < 1e-9:
            raise ValueError('Degenerate anatomical landmarks')
        return x / length

    h = bones['Hips']
    up = unit(bones['Head'] - h)
    lateral = bones['LeftArm'] - bones['RightArm']
    side = unit(lateral - up * np.dot(lateral, up))
    waist_at = h + waist * (bones['Spine1'] - h)
    neck_at = bones['Neck'] + neck * (bones['Head'] - bones['Neck'])
    labels = np.full(len(points), 1, dtype=np.int8)  # torso
    labels[(points - waist_at) @ up < 0] = 3
    labels[(points - neck_at) @ up >= 0] = 0
    for prefix, sign in [('Left', 1), ('Right', -1)]:
        same_side = sign * ((points - h) @ side) > 0
        wrist = bones[prefix + 'Hand']
        arm_dir = unit(wrist - bones[prefix + 'ForeArm'])
        if sign * np.dot(arm_dir, side) < .55:
            raise ValueError('Expected a T-pose with horizontally extended arms')
        hands = same_side & (((points - wrist) @ arm_dir) >= 0) & (labels == 1)
        labels[hands] = 2
        ankle = bones[prefix + 'Foot']
        feet = same_side & (((points - ankle) @ up) <= 0) & (labels == 3)
        labels[feet] = 4
    return labels


def cli():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('body', type=Path, help='Verified animated body .blend')
    p.add_argument('-o', '--output', type=Path, help='New modular .blend')
    p.add_argument('--waist', type=float, default=.5,
                   help='Waist cut: fraction from Hips to Spine1 (default .5)')
    p.add_argument('--neck', type=float, default=.5,
                   help='Neck cut: fraction from Neck to Head (default .5)')
    p.add_argument('--blender', default=os.environ.get('BLENDER_BIN', 'blender'))
    p.add_argument('--overwrite', action='store_true')
    a = p.parse_args()
    src = a.body.expanduser().resolve()
    out = (a.output or src.with_name(src.stem + '_modular.blend')).expanduser().resolve()
    if not src.is_file() or src.suffix.lower() != '.blend':
        p.error('Provide an existing animated .blend file')
    if out.suffix.lower() != '.blend' or out == src:
        p.error('Output must be a different .blend file')
    if not 0 <= a.waist <= 1 or not 0 <= a.neck <= 1:
        p.error('--waist and --neck must be between 0 and 1')
    if out.exists() and not a.overwrite:
        p.error(f'Output exists: {out}; use --overwrite or another path')
    blender = shutil.which(os.path.expanduser(a.blender))
    if not blender:
        p.error('Blender not found; use --blender /snap/bin/blender')
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='.split_body_', dir=out.parent) as td:
        tmp = Path(td)
        stage = tmp / 'modular.blend'
        cfg = tmp / 'config.json'
        cfg.write_text(json.dumps(dict(output=str(stage), waist=a.waist, neck=a.neck)))
        subprocess.run([blender, '--background', '--factory-startup', str(src),
                        '--python-exit-code', '1', '--python', str(Path(__file__).resolve()),
                        '--', '--worker', str(cfg)], check=True)
        if not stage.is_file() or stage.stat().st_size == 0:
            raise RuntimeError('Missing staged Blender file')
        if out.exists() and not a.overwrite:
            raise RuntimeError('Output appeared during processing; refusing overwrite')
        os.replace(stage, out)
    print(f'\nSaved: {out}')
    print(f'Open: blender {shlex.quote(str(out))}')


def world_xyz(obj):
    import bpy
    import numpy as np
    ob = obj.evaluated_get(bpy.context.evaluated_depsgraph_get())
    a = np.empty(len(ob.data.vertices)*3, dtype=np.float32)
    ob.data.vertices.foreach_get('co', a)
    m = np.array(ob.matrix_world, dtype=np.float64)
    xyz = a.reshape(-1, 3) @ m[:3,:3].T + m[:3,3]
    if not np.isfinite(xyz).all():
        raise RuntimeError(f'{obj.name}: nonfinite evaluated coordinates')
    return xyz


def landmarks(rig):
    import numpy as np
    names = ['Hips', 'Spine1', 'Neck', 'Head'] + [s+b for s in ('Left','Right')
                   for b in ('Arm','ForeArm','Hand','Foot')]
    def key(s):
        return re.sub(r'^mixamorig\d*', '', re.sub(r'[^a-z0-9]', '', s.lower()))
    result = {}
    for name in names:
        found = [b for b in rig.data.bones if key(b.name) == name.lower()]
        if len(found) != 1:
            raise RuntimeError(f'Expected one Mixamo bone {name}; found {len(found)}')
        result[name] = np.array(found[0].head_local, dtype=np.float64)
    return result


def worker(cfg):
    import bpy
    import numpy as np
    c = json.loads(Path(cfg).read_text())
    scene = bpy.context.scene
    rigs = [o for o in scene.objects if o.type == 'ARMATURE']
    if len(rigs) != 1:
        raise RuntimeError('Expected one armature')
    rig = rigs[0]
    meshes = [o for o in scene.objects if o.type == 'MESH' and any(
        m.type == 'ARMATURE' and m.object == rig for m in o.modifiers)]
    if len(meshes) != 1:
        raise RuntimeError('Expected one mesh bound to the armature')
    obj = meshes[0]
    if obj.mode != 'OBJECT':
        raise RuntimeError('Save source in Object Mode first')
    if (len(obj.modifiers) != 1 or obj.modifiers[0].type != 'ARMATURE'
            or obj.data.shape_keys or obj.animation_data or obj.constraints):
        raise RuntimeError('Expected one armature modifier, no mesh animation, constraints or shape keys')
    if obj.children:
        raise RuntimeError('Source body has child objects; this prototype does not move them')
    mod = obj.modifiers[0]
    if not mod.show_viewport or not mod.show_render:
        raise RuntimeError('Armature modifier must be enabled')
    # Current asset is textured PBR, not a vertex-color or custom-attribute asset.
    me = obj.data
    if len(me.color_attributes):
        raise RuntimeError('Vertex-color meshes are not supported by this prototype')
    if not len(me.polygons) or not len(me.vertices):
        raise RuntimeError('Empty body mesh')
    if not rig.animation_data:
        raise RuntimeError('Body skeleton has no animation data')
    rig.data.pose_position = 'REST'
    bpy.context.view_layer.update()
    xform = obj.matrix_world.copy()
    to_rig = rig.matrix_world.inverted() @ xform
    coords = [tuple(v.co) for v in me.vertices]
    face_vertices = [tuple(p.vertices) for p in me.polygons]
    centroids = np.array([tuple(to_rig @ p.center) for p in me.polygons])
    labels = classify(centroids, landmarks(rig), c['waist'], c['neck'])
    used = set(v for f in face_vertices for v in f)
    if len(used) != len(coords):
        raise RuntimeError('Source has loose vertices; clean them before splitting')
    uv_names = [layer.name for layer in me.uv_layers]
    uv_values = {layer.name: [tuple(x.uv) for x in layer.data] for layer in me.uv_layers}
    active_uv = me.uv_layers.active.name if me.uv_layers.active else None
    render_uv = next((l.name for l in me.uv_layers if l.active_render), None)
    corner_normals = [tuple(n.vector) for n in me.corner_normals]
    if len(corner_normals) != len(me.loops):
        raise RuntimeError('Unable to capture original per-corner normals')
    groups = [g.name for g in obj.vertex_groups]
    weights = [tuple((g.group, float(g.weight)) for g in v.groups) for v in me.vertices]
    deform_names = {b.name for b in rig.data.bones if b.use_deform}
    if any(not any(groups[g] in deform_names and w > 1e-8 for g,w in ws) for ws in weights):
        raise RuntimeError('Source contains unweighted vertices')
    source_faces = len(me.polygons)
    source_vertices = len(me.vertices)
    me.calc_loop_triangles()
    source_triangles = len(me.loop_triangles)
    print(f'Source: {source_vertices:,} vertices; {source_faces:,} faces; '
          f'{source_triangles:,} triangles; {len(rig.data.bones)} bones', flush=True)
    print('Slot assignment uses anatomical planes and existing face centers.', flush=True)
    col = bpy.data.collections.new('BodySlots')
    scene.collection.children.link(col)
    parts = []
    for slot_id, name in enumerate(SLOTS):
        ids = np.flatnonzero(labels == slot_id).tolist()
        if not ids:
            raise RuntimeError(f'Empty slot {name}; check source pose and landmarks')
        vertex_ids = sorted({v for i in ids for v in face_vertices[i]})
        mapping = {v: i for i,v in enumerate(vertex_ids)}
        faces = [tuple(mapping[v] for v in face_vertices[i]) for i in ids]
        data = bpy.data.meshes.new('Body_' + name + '_Mesh')
        data.from_pydata([coords[v] for v in vertex_ids], [], faces)
        data.update()
        if len(data.polygons) != len(ids):
            raise RuntimeError(f'{name}: face count changed')
        for mat in me.materials:
            data.materials.append(mat)
        loops = []
        for dst, i in zip(data.polygons, ids):
            src = me.polygons[i]
            if tuple(dst.vertices) != tuple(mapping[v] for v in src.vertices):
                raise RuntimeError('Face order changed during construction')
            dst.material_index = src.material_index
            dst.use_smooth = src.use_smooth
            loops.extend(src.loop_indices)
        for uv_name in uv_names:
            layer = data.uv_layers.new(name=uv_name)
            for dst, src_loop in zip(layer.data, loops):
                dst.uv = uv_values[uv_name][src_loop]
            if uv_name == render_uv:
                layer.active_render = True
        if active_uv:
            data.uv_layers.active = data.uv_layers[active_uv]
        data.normals_split_custom_set([corner_normals[i] for i in loops])
        data.update()
        part = bpy.data.objects.new('Body_' + name, data)
        col.objects.link(part)
        part.parent = obj.parent
        part.parent_type = obj.parent_type
        if obj.parent_type == 'BONE':
            part.parent_bone = obj.parent_bone
        part.matrix_parent_inverse = obj.matrix_parent_inverse.copy()
        part.matrix_basis = obj.matrix_basis.copy()
        # Preserve any object-linked material overrides too.
        for dst, src in zip(part.material_slots, obj.material_slots):
            dst.link = src.link
            dst.material = src.material
        dst_groups = [part.vertex_groups.new(name=g) for g in groups]
        for v, source_id in enumerate(vertex_ids):
            for g,w in weights[source_id]:
                dst_groups[g].add([v], w, 'REPLACE')
        newmod = part.modifiers.new(mod.name, 'ARMATURE')
        newmod.object = rig
        for prop in ('use_vertex_groups', 'use_bone_envelopes', 'use_deform_preserve_volume',
                     'use_multi_modifier', 'vertex_group', 'invert_vertex_group', 'show_viewport', 'show_render'):
            setattr(newmod, prop, getattr(mod, prop))
        part['equipment_slot'] = name.lower()
        part['base_body'] = 'human_male'
        data.calc_loop_triangles()
        parts.append((part, np.array(vertex_ids, dtype=np.int64), len(ids), len(data.loop_triangles)))
        print(f'  {part.name}: {len(vertex_ids):,} vertices, {len(ids):,} faces, '
              f'{len(data.loop_triangles):,} triangles', flush=True)
    if sum(x[2] for x in parts) != source_faces or sum(x[3] for x in parts) != source_triangles:
        raise RuntimeError('Face/triangle conservation failed')
    if not np.array_equal(np.unique(np.concatenate([x[1] for x in parts])), np.arange(source_vertices)):
        raise RuntimeError('Source vertex coverage failed')
    # Check actual evaluated world positions of all vertices, including duplicates at slot boundaries.
    frames = np.linspace(scene.frame_start, scene.frame_end, 5)
    rig.data.pose_position = 'REST'
    bpy.context.view_layer.update()
    ref = world_xyz(obj)
    scale = float(np.linalg.norm(np.ptp(ref, axis=0)))
    if scale <= 0:
        raise RuntimeError('Zero-sized reference body')
    tol = scale * 1e-5
    def compare(label):
        bpy.context.view_layer.update()
        ref = world_xyz(obj)
        err = max(float(np.linalg.norm(world_xyz(part) - ref[ids], axis=1).max())
                  for part,ids,_,_ in parts)
        print(f'  {label}: max world-space vertex error {err:.8g} (limit {tol:.8g})', flush=True)
        if err > tol:
            raise RuntimeError(f'Geometry or skinning changed at {label}')
        return ref
    compare('REST')
    rig.data.pose_position = 'POSE'
    first = None
    motion = 0.0
    for frame in frames:
        f = math.floor(frame)
        scene.frame_set(f, subframe=float(frame-f))
        xyz = compare(f'Frame {frame:g}')
        if first is None:
            first = xyz.copy()
        else:
            motion = max(motion, float(np.linalg.norm(xyz-first, axis=1).max()))
    if motion <= scale*1e-6:
        raise RuntimeError('No animation motion found in scene playback range')
    # Remove only original body object in this in-memory copy; keep its armature and animations.
    bpy.data.objects.remove(obj, do_unlink=True)
    scene.frame_set(scene.frame_start)
    for o in bpy.context.view_layer.objects:
        o.select_set(False)
    for part,_,_,_ in parts:
        part.hide_set(False)
        part.select_set(True)
    bpy.context.view_layer.objects.active = parts[1][0]
    for screen in bpy.data.screens:
        for area in screen.areas:
            if area.type == 'VIEW_3D':
                area.spaces.active.overlay.show_overlays = False
    bpy.ops.file.pack_all()
    bpy.ops.wm.save_as_mainfile(filepath=c['output'])
    print(f'PASS: all {source_faces:,} faces conserved; five slots, one skeleton, '
          'all vertices verified in rest pose and five animated samples.', flush=True)


if __name__ == '__main__':
    try:
        if '--worker' in sys.argv:
            worker(sys.argv[sys.argv.index('--worker')+1])
        else:
            cli()
    except subprocess.CalledProcessError as exc:
        sys.exit(f'Blender failed (exit {exc.returncode}); source unchanged')
