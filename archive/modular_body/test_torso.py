#!/usr/bin/env python3
"""Create two interchangeable torso prototypes in a copy of a modular .blend.

A: exact body geometry with procedural linen material.
B: same geometry and skin weights, with a small seam-preserving outward offset.
Both use the original armature and animation. No AI inference or rerigging.
"""
import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import json

NAMES = ('Body_Torso', 'Torso_Linen_A', 'Torso_Linen_B')
PARTS = ('Body_Head', 'Body_Hands', 'Body_Legs', 'Body_Feet')


def cli():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('body', type=Path)
    p.add_argument('-o', '--output', type=Path)
    p.add_argument('--inflate', type=float, default=.008,
                   help='Maximum offset as fraction of body height (default .008)')
    p.add_argument('--show', choices=('body', 'a', 'b'), default='b')
    p.add_argument('--blender', default=os.environ.get('BLENDER_BIN', 'blender'))
    p.add_argument('--overwrite', action='store_true')
    a = p.parse_args()
    src = a.body.expanduser().resolve()
    dst = (a.output or src.with_name(src.stem + '_torso_test.blend')).expanduser().resolve()
    if not src.is_file() or src.suffix.lower() != '.blend':
        p.error('Expected an existing modular .blend')
    if dst == src or dst.suffix.lower() != '.blend':
        p.error('Output must be a different .blend file')
    if dst.exists() and not a.overwrite:
        p.error('Output already exists; use --overwrite')
    if not 0 < a.inflate <= .025:
        p.error('--inflate must be greater than 0 and at most .025')
    blender = shutil.which(os.path.expanduser(a.blender))
    if not blender:
        p.error('Blender not found; use --blender /snap/bin/blender')
    dst.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='.torso_test_', dir=dst.parent) as td:
        stage = Path(td) / 'test.blend'
        cfg = Path(td) / 'config.json'
        cfg.write_text(json.dumps({'output': str(stage), 'inflate': a.inflate, 'show': a.show}))
        subprocess.run([blender, '--background', '--factory-startup', str(src),
                        '--python-exit-code', '1', '--python', str(Path(__file__).resolve()),
                        '--', '--worker', str(cfg)], check=True)
        if not stage.is_file() or not stage.stat().st_size:
            raise RuntimeError('No Blender output produced')
        if dst.exists() and not a.overwrite:
            raise RuntimeError('Output appeared during processing; refusing overwrite')
        os.replace(stage, dst)
    print(f'Saved: {dst}\nOpen: blender "{dst}"')


def worker(config):
    import bpy
    import numpy as np
    from mathutils.kdtree import KDTree
    from mathutils import Vector
    c = json.loads(Path(config).read_text())
    scene = bpy.context.scene
    body = bpy.data.objects.get(NAMES[0])
    others = [bpy.data.objects.get(n) for n in PARTS]
    if body is None or any(o is None for o in others):
        raise RuntimeError('Expected five Body_* meshes from split_body.py')
    if any(o.type != 'MESH' or o.mode != 'OBJECT' for o in [body] + others):
        raise RuntimeError('Save modular meshes in Object Mode first')
    if any(bpy.data.objects.get(n) for n in NAMES[1:]):
        raise RuntimeError('This file already contains test variants; use original modular file')
    if body.data.shape_keys or len(body.modifiers) != 1 or body.modifiers[0].type != 'ARMATURE':
        raise RuntimeError('Expected the original simple skinned torso')
    rig = body.modifiers[0].object
    if rig is None or rig.type != 'ARMATURE' or not rig.animation_data:
        raise RuntimeError('Missing animated skeleton')
    if any(not any(m.type == 'ARMATURE' and m.object == rig for m in o.modifiers) for o in others):
        raise RuntimeError('All original parts must use the same armature')
    rig.data.pose_position = 'REST'
    for o in [body] + others:
        o.hide_set(False)
    bpy.context.view_layer.update()

    def coords(o, evaluated=False):
        q = o.evaluated_get(bpy.context.evaluated_depsgraph_get()) if evaluated else o
        p = np.empty(len(q.data.vertices)*3, dtype=np.float32)
        q.data.vertices.foreach_get('co', p)
        m = np.asarray(q.matrix_world, dtype=float)
        return p.reshape(-1,3).astype(float) @ m[:3,:3].T + m[:3,3]

    original = coords(body)
    other_xyz = np.concatenate([coords(o) for o in others])
    all_xyz = np.concatenate([original, other_xyz])
    # Use the rig's anatomical up direction, not a hardcoded world axis.
    def bone(s):
        found = [b for b in rig.data.bones if b.name.split(':')[-1].lower() == s.lower()]
        if len(found) != 1:
            raise RuntimeError(f'Expected exactly one {s} bone')
        return rig.matrix_world @ found[0].head_local
    up = np.array((bone('Head') - bone('Hips')).normalized(), dtype=float)
    height = float(np.ptp(all_xyz @ up))
    if height <= 0 or not np.isfinite(all_xyz).all():
        raise RuntimeError('Invalid body dimensions')
    tol = height * 1e-5
    tree = KDTree(len(other_xyz))
    for i,p in enumerate(other_xyz):
        tree.insert(Vector(p), i)
    tree.balance()
    dist = np.array([tree.find(Vector(p))[2] for p in original])
    seam = dist <= tol
    if not seam.any():
        raise RuntimeError('No common boundary vertices found; use original split output')
    # Smoothly taper to zero near all neighboring slots. Keep shared vertices fixed.
    t = np.clip((dist-tol)/(height*.035), 0., 1.)
    fade = t*t*(3.-2.*t)
    fade[seam] = 0.

    mat = bpy.data.materials.new('Prototype_Linen')
    mat.use_nodes = True
    mat.diffuse_color = (.58,.43,.27,1)
    nt = mat.node_tree
    shader = next(n for n in nt.nodes if n.type == 'BSDF_PRINCIPLED')
    shader.inputs['Roughness'].default_value = .85
    tc = nt.nodes.new('ShaderNodeTexCoord')
    noise = nt.nodes.new('ShaderNodeTexNoise')
    noise.inputs['Scale'].default_value = 95
    noise.inputs['Detail'].default_value = 2
    ramp = nt.nodes.new('ShaderNodeValToRGB')
    ramp.color_ramp.elements[0].color = (.32,.24,.15,1)
    ramp.color_ramp.elements[1].color = (.72,.61,.43,1)
    bump = nt.nodes.new('ShaderNodeBump')
    bump.inputs['Strength'].default_value = .15
    bump.inputs['Distance'].default_value = height*.0004
    nt.links.new(tc.outputs['Generated'], noise.inputs['Vector'])
    nt.links.new(noise.outputs['Fac'], ramp.inputs['Fac'])
    nt.links.new(ramp.outputs['Color'], shader.inputs['Base Color'])
    nt.links.new(noise.outputs['Fac'], bump.inputs['Height'])
    nt.links.new(bump.outputs['Normal'], shader.inputs['Normal'])

    col = bpy.data.collections.new('TorsoAlternatives')
    scene.collection.children.link(col)
    variants = []
    for name in NAMES[1:]:
        o = body.copy()
        o.data = body.data.copy()
        o.name = name
        col.objects.link(o)
        o.hide_set(False)
        o.hide_render = False
        o.data.materials.clear()
        o.data.materials.append(mat)
        o.material_slots[0].link = 'DATA'
        for p in o.data.polygons:
            p.material_index = 0
        o['equipment_slot'] = 'torso'
        variants.append(o)
    a,b = variants
    # Average normals across coincident UV-split vertices so they stay coincident.
    # Transform normals into world space with the inverse-transpose matrix.
    normal_matrix = body.matrix_world.to_3x3().inverted().transposed()
    normals = np.array([tuple(normal_matrix @ v.normal) for v in body.data.vertices], dtype=float)
    weld_tol = height * 1e-7
    key = np.rint(original / weld_tol).astype(np.int64)
    _, inv = np.unique(key, axis=0, return_inverse=True)
    sums = np.zeros((int(inv.max())+1,3),dtype=float)
    np.add.at(sums, inv, normals)
    normals = sums[inv]
    normals /= np.maximum(np.linalg.norm(normals,axis=1,keepdims=True), 1e-15)
    delta = normals * (fade * height * c['inflate'])[:,None]
    local_inv = np.asarray(body.matrix_world.to_3x3().inverted(), dtype=float)
    for v,d in zip(b.data.vertices, delta @ local_inv.T):
        v.co += Vector(d)
    # Keep inherited custom normals: at small offsets these preserve shading continuity.
    b.data.update()
    bpy.context.view_layer.update()
    if not np.array_equal(coords(a), original):
        raise RuntimeError('Material-only variant changed base geometry')
    if np.max(np.linalg.norm(coords(b)[seam]-original[seam],axis=1)) > tol:
        raise RuntimeError('Shaped variant moved a shared boundary')
    def weights(o):
        return [tuple((g.group,g.weight) for g in v.groups) for v in o.data.vertices]
    ref_weights = weights(body)
    for o in variants:
        if weights(o) != ref_weights or o.modifiers[0].object != rig:
            raise RuntimeError('Variant changed skin binding or weights')
    # Compare original vs exact-copy animation, and shaped variant at seam vertices.
    rig.data.pose_position = 'POSE'
    for frame in np.linspace(scene.frame_start, scene.frame_end, 5).round().astype(int):
        scene.frame_set(int(frame))
        bpy.context.view_layer.update()
        ref = coords(body, True)
        if np.max(np.linalg.norm(coords(a, True)-ref,axis=1)) > tol:
            raise RuntimeError(f'Material variant changed animation at frame {frame}')
        if np.max(np.linalg.norm(coords(b, True)[seam]-ref[seam],axis=1)) > tol:
            raise RuntimeError(f'Shaped variant opened a seam at frame {frame}')
    print(f'PASS: identical skin weights; {int(seam.sum())} shared boundary vertices fixed; five sampled poses')
    print(f'Maximum rest-pose offset: {np.max(np.linalg.norm(delta,axis=1))/height:.3%} of body height')
    visible = NAMES[('body','a','b').index(c['show'])]
    for o in [body]+variants:
        o.hide_set(o.name != visible)
        o.hide_render = o.name != visible
    scene.frame_set(scene.frame_start)
    for o in bpy.context.view_layer.objects:
        o.select_set(False)
    active = bpy.data.objects[visible]
    active.select_set(True)
    bpy.context.view_layer.objects.active = active
    for screen in bpy.data.screens:
        for area in screen.areas:
            if area.type == 'VIEW_3D':
                area.spaces.active.overlay.show_overlays = False
                area.spaces.active.shading.type = 'MATERIAL'
    bpy.ops.file.pack_all()
    bpy.ops.wm.save_as_mainfile(filepath=c['output'])
    print('Variants: Body_Torso (original), Torso_Linen_A (material), Torso_Linen_B (shaped).')
    print('Only one should be visible at a time. Procedural linen is for Blender preview, not baked GLB export.')


if __name__ == '__main__':
    try:
        if '--worker' in sys.argv:
            worker(sys.argv[sys.argv.index('--worker')+1])
        else:
            cli()
    except subprocess.CalledProcessError as e:
        sys.exit(f'Blender failed ({e.returncode}); source unchanged')
