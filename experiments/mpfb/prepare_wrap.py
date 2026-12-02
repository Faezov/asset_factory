"""Prepare an anatomical alignment preview. Run inside Blender, not system Python.

blender --background generated/mpfb_male.blend --python-exit-code 1 \
  --python prepare_wrap.py -- --target generated/human_male_walk.blend \
  -o generated/wrap_pair.blend

The preview contains only two rest-pose surfaces, not a usable rigged character.
No nonrigid deformation or pose changes are performed. Inputs are never saved.
"""
import argparse
import math
import sys
from pathlib import Path

import bpy
import numpy as np
from mathutils import Matrix


def arguments():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--target', required=True, type=Path)
    p.add_argument('-o', '--output', required=True, type=Path)
    p.add_argument('--overwrite', action='store_true')
    return p.parse_args(sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else [])


def rig_and_mesh(objects, preferred=None):
    rigs = [o for o in objects if o.type == 'ARMATURE']
    candidates = [(o, m.object) for o in objects if o.type == 'MESH'
                  for m in o.modifiers if m.type == 'ARMATURE' and m.object in rigs]
    if preferred:
        candidates = [pair for pair in candidates if pair[0].name == preferred]
    if not candidates:
        raise RuntimeError('No skinned body mesh found: ' + str([o.name for o in objects]))
    mesh, rig = max(candidates, key=lambda pair: len(pair[0].data.vertices))
    return rig, mesh


def joints(rig):
    return {b.name.rsplit(':', 1)[-1]: np.array(rig.matrix_world @ b.head_local, dtype=float)
            for b in rig.data.bones}


def similarity(source, destination):
    """Proper similarity transform from source to destination (column convention)."""
    a, b = source.mean(0), destination.mean(0)
    x, y = source - a, destination - b
    u, s, vt = np.linalg.svd(x.T @ y)
    d = np.ones(3)
    if np.linalg.det(vt.T @ u.T) < 0:
        d[-1] = -1
    r = vt.T @ np.diag(d) @ u.T
    scale = float(s @ d / np.sum(x*x))
    if not np.isfinite(scale) or scale <= 0:
        raise ValueError('Invalid alignment scale')
    t = b - scale * r @ a
    return scale, r, t


def extract(obj, name, deps):
    evaluated = obj.evaluated_get(deps)
    mesh = bpy.data.meshes.new_from_object(evaluated, preserve_all_data_layers=True, depsgraph=deps)
    mesh.transform(obj.matrix_world)
    mesh.name = name
    return mesh


def angle(a, b):
    norm = np.linalg.norm(a)*np.linalg.norm(b)
    return float(np.degrees(np.arccos(np.clip(a @ b / norm, -1, 1)))) if norm > 1e-10 else float('nan')


def main():
    args = arguments()
    target_path, output = args.target.resolve(), args.output.resolve()
    template_path = Path(bpy.data.filepath).resolve()
    if output.suffix.lower() != '.blend' or target_path.suffix.lower() != '.blend':
        raise ValueError('Use .blend input and output files')
    if output in (target_path, template_path):
        raise ValueError('Output cannot be either input')
    if output.exists() and not args.overwrite:
        raise FileExistsError(f'{output} exists; use --overwrite')
    if not target_path.is_file():
        raise FileNotFoundError(target_path)
    scene = bpy.context.scene
    template_objects = list(scene.objects)
    tr, tm = rig_and_mesh(template_objects, 'Human')
    if any(m.type == 'MASK' and m.name.startswith('Delete.') for m in tm.modifiers):
        raise RuntimeError('Use an undressed MPFB template, not an outfit-masked body')
    # Preserve original HM08 vertex IDs through the evaluated helper mask when supported.
    attr = tm.data.attributes.get('template_vertex_id')
    if attr is None:
        attr = tm.data.attributes.new('template_vertex_id', 'INT', 'POINT')
    attr.data.foreach_set('value', np.arange(len(tm.data.vertices), dtype=np.int32))
    with bpy.data.libraries.load(str(target_path), link=False) as (src, dst):
        dst.objects = list(src.objects)
    imported = [o for o in dst.objects if o is not None]
    for o in imported:
        if o.name not in scene.objects:
            scene.collection.objects.link(o)
    sr, sm = rig_and_mesh(imported)
    for rig in (tr, sr):
        rig.hide_set(False)
        rig.data.pose_position = 'REST'
    for obj in (tm, sm):
        obj.hide_set(False)
    bpy.context.view_layer.update()
    a, b = joints(tr), joints(sr)
    # Arms are deliberately excluded: they may be A-pose versus T-pose.
    core = ['Hips', 'Spine', 'Spine1', 'Spine2', 'Neck', 'Head',
            'LeftUpLeg', 'RightUpLeg', 'LeftLeg', 'RightLeg', 'LeftFoot', 'RightFoot']
    names = [n for n in core if n in a and n in b]
    if len(names) < 6:
        raise RuntimeError(f'Insufficient shared core joints: {names}; template={sorted(a)}; target={sorted(b)}')
    X, Y = np.array([b[n] for n in names]), np.array([a[n] for n in names])
    s, r, t = similarity(X, Y)
    aligned = {n: s*r@p+t for n,p in b.items()}
    T = np.eye(4)
    T[:3,:3] = s*r
    T[:3,3] = t
    deps = bpy.context.evaluated_depsgraph_get()
    m1 = extract(tm, 'Template_surface', deps)
    m2 = extract(sm, 'Pixal_surface', deps)
    m2.transform(Matrix(T.tolist()))
    print('Template:', tm.name, 'rig:', tr.name, 'vertices:', len(m1.vertices))
    print('Target:', sm.name, 'rig:', sr.name, 'vertices:', len(m2.vertices))
    print('Shared core landmarks:', names)
    print('Similarity scale:', s)
    verts = np.empty(len(m1.vertices)*3, dtype=np.float32)
    m1.vertices.foreach_get('co', verts)
    height = float(np.ptp(verts.reshape(-1,3)[:,2]))
    if height <= 0:
        raise RuntimeError('Invalid template height')
    rmse = np.sqrt(np.mean(np.sum((X @ (s*r).T + t - Y)**2, axis=1)))
    print(f'Core joint RMSE: {100*rmse/height:.2f}% of template height')
    print('Rest pose segment differences (degrees):')
    for side in ('Left','Right'):
        for start,end in [('Arm','ForeArm'),('ForeArm','Hand'),('UpLeg','Leg'),('Leg','Foot')]:
            n1,n2 = side+start,side+end
            if all(n in a and n in aligned for n in (n1,n2)):
                deg = angle(a[n2]-a[n1],aligned[n2]-aligned[n1])
                print(f'  {n1} -> {n2}: {deg:.1f}')
    print('Original template vertex IDs retained:', bool(m1.attributes.get('template_vertex_id')))
    # This is a disposable geometry-only inspection file. No input is saved.
    for o in list(scene.objects):
        bpy.data.objects.remove(o, do_unlink=True)
    for name, mesh, wire, color in [('Template_MPFb',m1,True,(0.12,0.55,1,1)),('Target_Pixal3D',m2,False,(0.65,0.5,0.36,1))]:
        o = bpy.data.objects.new(name, mesh)
        scene.collection.objects.link(o)
        o.color = color
        o.display_type = 'WIRE' if wire else 'SOLID'
        o.show_in_front = wire
        o.select_set(wire)
        if wire:
            bpy.context.view_layer.objects.active = o
    for screen in bpy.data.screens:
        for area in screen.areas:
            if area.type == 'VIEW_3D':
                area.spaces.active.shading.color_type = 'OBJECT'
    output.parent.mkdir(parents=True, exist_ok=True)
    bpy.ops.wm.save_as_mainfile(filepath=str(output))
    print('Saved alignment preview:', output)
    print('No non-rigid wrapping or rig modifications applied to the input files.')


if __name__ == '__main__':
    main()
