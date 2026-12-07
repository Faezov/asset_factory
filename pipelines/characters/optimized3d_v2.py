#!/usr/bin/env python3
"""Optimize a single skinned, animated FBX character and verify its GLB round trip.

Run with ordinary Python; Blender performs the work in two independent processes.
Designed for the Asset Factory's one-mesh, one-armature, one-clip FBX files.
"""
import argparse
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile


def cli():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('model', type=Path, help='Animated FBX from rig3d.py')
    p.add_argument('--triangles', type=int, default=50000)
    p.add_argument('--weld-seams', action='store_true', help='Reconnect coincident pairs of border edges before collapse; retain per-corner UVs')
    p.add_argument('--no-decimate', action='store_true', help='Only convert and verify')
    p.add_argument('-o', '--output', type=Path)
    p.add_argument('--preview-blend', action='store_true', help='Save clean Blender inspection scene')
    p.add_argument('--blender', default=os.environ.get('BLENDER_BIN', 'blender'))
    p.add_argument('--overwrite', action='store_true')
    a = p.parse_args()
    source = a.model.expanduser().resolve()
    output = (a.output or source.with_name(source.stem + '_optimized_v2.glb')).expanduser().resolve()
    preview = output.with_suffix('.blend')
    if not source.is_file() or source.suffix.lower() != '.fbx':
        p.error('Provide an existing animated FBX.')
    if output.suffix.lower() != '.glb' or a.triangles < 4:
        p.error('Output must be GLB and triangle budget at least 4.')
    destinations = [output] + ([preview] if a.preview_blend else [])
    if not a.overwrite and any(p.exists() for p in destinations):
        p.error('Output already exists. Use --overwrite or a new output path.')
    blender = shutil.which(os.path.expanduser(a.blender))
    if not blender:
        p.error('Blender not found. Use --blender /snap/bin/blender.')
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='optimize_v2_', dir=output.parent) as td:
        work = Path(td)
        cfg = work / 'config.json'
        staged = work / 'model.glb'
        staged_blend = work / 'inspection.blend'
        cfg.write_text(json.dumps(dict(source=str(source), glb=str(staged),
            blend=str(staged_blend) if a.preview_blend else None,
            reference=str(work / 'reference.npz'), meta=str(work / 'meta.json'),
            triangles=a.triangles, no_decimate=a.no_decimate, weld_seams=a.weld_seams)))
        for mode in ('build', 'verify'):
            print(f'\n=== {mode.upper()} ===', flush=True)
            cmd = [blender, '--background', '--factory-startup', '--python-exit-code', '1',
                   '--python', str(Path(__file__).resolve()), '--', '--worker', mode, str(cfg)]
            subprocess.run(cmd, check=True)
        if not staged.is_file() or (a.preview_blend and not staged_blend.is_file()):
            raise RuntimeError('Missing staged output')
        if not a.overwrite and any(p.exists() for p in destinations):
            raise RuntimeError('Destination appeared during build; refusing overwrite')
        if a.preview_blend:
            os.replace(staged_blend, preview)
        os.replace(staged, output)
    print(f'\nVERIFIED GLB: {output} ({output.stat().st_size / 1024**2:.1f} MiB)')
    if a.preview_blend:
        print(f'Open inspection scene: blender {shlex_quote(str(preview))}')


def shlex_quote(s):
    import shlex
    return shlex.quote(s)


def triangle_count(obj):
    obj.data.calc_loop_triangles()
    return len(obj.data.loop_triangles)


def get_character():
    import bpy
    rigs = [o for o in bpy.context.scene.objects if o.type == 'ARMATURE']
    meshes = [o for o in bpy.context.scene.objects if o.type == 'MESH' and len(o.data.polygons)]
    if len(rigs) != 1 or len(meshes) != 1:
        raise RuntimeError(f'Expected one armature and one mesh, found {len(rigs)} and {len(meshes)}')
    rig, mesh = rigs[0], meshes[0]
    modifiers = list(mesh.modifiers)
    if len(modifiers) != 1 or modifiers[0].type != 'ARMATURE' or modifiers[0].object != rig:
        raise RuntimeError('Expected one live armature modifier bound to the character skeleton')
    if mesh.data.shape_keys:
        raise RuntimeError('Shape keys are not supported by this character optimizer')
    return rig, mesh


def clip_range(rig):
    ad = rig.animation_data
    if not ad:
        raise RuntimeError('Armature has no animation')
    strips = [s for t in ad.nla_tracks if not t.mute for s in t.strips if not s.mute]
    if ad.action and not strips:
        start, end = ad.action.frame_range
    elif not ad.action and len(strips) == 1:
        start, end = strips[0].frame_start, strips[0].frame_end
    else:
        raise RuntimeError('Expected one active action or one active NLA strip; multiple clips unsupported')
    if end <= start:
        raise RuntimeError('Animation duration is zero')
    return float(start), float(end)


def at_frame(scene, f):
    frame = math.floor(f)
    scene.frame_set(frame, subframe=f-frame)


def world_vertices(obj, evaluated=True):
    import bpy
    import numpy as np
    ob = obj.evaluated_get(bpy.context.evaluated_depsgraph_get()) if evaluated else obj
    data = ob.data
    xyz = np.empty(len(data.vertices)*3, dtype=np.float32)
    data.vertices.foreach_get('co', xyz)
    mat = np.asarray(ob.matrix_world, dtype=np.float64)
    xyz = xyz.reshape(-1, 3) @ mat[:3,:3].T + mat[:3,3]
    if len(xyz) == 0 or not np.isfinite(xyz).all():
        raise RuntimeError('Empty or nonfinite mesh geometry')
    return xyz


def sample(xyz, n=12000):
    import numpy as np
    return xyz[np.linspace(0, len(xyz)-1, min(n,len(xyz)), dtype=int)]


def snapshot(rig, mesh):
    import bpy
    import numpy as np
    scene = bpy.context.scene
    lo, hi = clip_range(rig)
    poses, bounds = [], []
    rig.data.pose_position = 'POSE'
    for t in (0., .25, .5, .75, 1.):
        at_frame(scene, lo+(hi-lo)*t)
        xyz = world_vertices(mesh)
        poses.append(sample(xyz))
        bounds.append(np.stack((xyz.min(axis=0), xyz.max(axis=0))))
    motion = max(float(np.linalg.norm(p-poses[0], axis=1).max()) for p in poses[1:])
    at_frame(scene, lo)
    return np.stack(poses), np.stack(bounds), motion


def weights(mesh, rig, normalize=False):
    """Preserve interpolated decimation weights; explicitly limit to four deform bones."""
    names = {b.name for b in rig.data.bones if b.use_deform}
    groups = {g.index:g for g in mesh.vertex_groups if g.name in names}
    missing = over = 0
    for v in mesh.data.vertices:
        values = [(g.group, float(g.weight)) for g in v.groups if g.group in groups and g.weight > 1e-8]
        if not values:
            missing += 1
            continue
        if len(values) > 4:
            over += 1
        if normalize:
            values.sort(key=lambda pair: -pair[1])
            keep = values[:4]
            total = sum(w for _, w in keep)
            # Capture indices and weights before changing the RNA collection.
            for i,w in values[4:]:
                groups[i].remove([v.index])
            for i,w in keep:
                groups[i].add([v.index], w/total, 'REPLACE')
    print(f'{mesh.name}: unweighted={missing}, >4 influences={over}, vertices={len(mesh.data.vertices)}', flush=True)
    if missing:
        raise RuntimeError('Mesh has vertices without positive deform weights')
    return over


def weld_skin_seams(mesh):
    """Reconnect paired geometric border edges on the proxy, averaging their seam weights."""
    from collections import defaultdict
    import bmesh
    from mathutils.kdtree import KDTree

    bm = bmesh.new()
    try:
        bm.from_mesh(mesh)
        border = [v for v in bm.verts if v.is_boundary]
        if not border:
            return
        coords = [v.co for v in border]
        span = max(max(p[i] for p in coords) - min(p[i] for p in coords) for i in range(3))
        tolerance = span * 1e-6
        weights = bm.verts.layers.deform.active
        if weights is None or tolerance <= 0:
            return
        tree = KDTree(len(border))
        for i, v in enumerate(border):
            tree.insert(v.co, i)
        tree.balance()
        # Coincidence alone is ambiguous at touching fingertips. Require both
        # endpoints of an open edge to coincide with another open edge.
        cluster = {}
        for i, v in enumerate(border):
            if v not in cluster:
                for _, j, _ in tree.find_range(v.co, tolerance):
                    cluster.setdefault(border[j], i)
        by_edge = defaultdict(list)
        for edge in bm.edges:
            if edge.is_boundary:
                a, b = edge.verts
                ia, ib = cluster[a], cluster[b]
                if ia != ib:
                    key = (min(ia, ib), max(ia, ib))
                    by_edge[key].append((a, b) if ia < ib else (b, a))
        parent = {}
        def root(v):
            while v in parent:
                v = parent[v]
            return v
        for matches in by_edge.values():
            if len(matches) == 2:
                for a, b in zip(*matches):
                    a, b = root(a), root(b)
                    if a != b:
                        parent[b] = a
        targets = {v: root(v) for v in parent}
        groups = defaultdict(list)
        for v, keep in targets.items():
            groups[keep].append(v)
        for keep, others in groups.items():
            totals = defaultdict(float)
            for v in [keep, *others]:
                for bone, value in v[weights].items():
                    totals[bone] += value
            total = sum(totals.values())
            if total > 0:
                for bone, value in totals.items():
                    keep[weights][bone] = value / total
        bmesh.ops.weld_verts(bm, targetmap=targets)
        bm.to_mesh(mesh)
        mesh.update()
        print(f'Reconnected {len(targets):,} split border vertices', flush=True)
    finally:
        bm.free()


def optimize(mesh, rig, budget, weld_seams=False):
    import bpy
    before = triangle_count(mesh)
    if before <= budget:
        return
    # The original animated object and its modifier are never applied or replaced.
    # Only the data from an isolated copy of its unposed base mesh is swapped in.
    proxy = mesh.copy()
    proxy.data = mesh.data.copy()
    proxy.name = '__decimation_proxy__'
    bpy.context.scene.collection.objects.link(proxy)
    proxy.animation_data_clear()
    proxy.parent = None
    for mod in list(proxy.modifiers):
        proxy.modifiers.remove(mod)
    for con in list(proxy.constraints):
        proxy.constraints.remove(con)
    proxy.hide_set(False)
    proxy.hide_viewport = False
    old_uv = len(mesh.data.uv_layers)
    names = [g.name for g in mesh.vertex_groups]
    bpy.ops.object.select_all(action='DESELECT')
    proxy.select_set(True)
    bpy.context.view_layer.objects.active = proxy
    if weld_seams:
        weld_skin_seams(proxy.data)
    mod = proxy.modifiers.new('RestMeshDecimate', 'DECIMATE')
    mod.decimate_type = 'COLLAPSE'
    mod.ratio = budget/before
    mod.use_collapse_triangulate = True
    if 'FINISHED' not in bpy.ops.object.modifier_apply(modifier=mod.name):
        raise RuntimeError('Decimation failed')
    if [g.name for g in proxy.vertex_groups] != names or len(proxy.data.uv_layers) < old_uv:
        raise RuntimeError('Decimation changed vertex group layout or lost UV layers')
    mesh.data = proxy.data
    bpy.data.objects.remove(proxy, do_unlink=True)
    bpy.context.view_layer.update()
    print(f'Triangles: {before:,} -> {triangle_count(mesh):,}', flush=True)
    if triangle_count(mesh) < 4:
        raise RuntimeError('Decimation destroyed geometry')


def compare(reference, refbounds, poses, bounds, label):
    import numpy as np
    from mathutils.kdtree import KDTree
    scale = float(np.max(np.linalg.norm(refbounds[:,1]-refbounds[:,0], axis=1)))
    if scale <= 0:
        raise RuntimeError('Reference mesh has zero dimensions')
    def distance(a,b):
        tree = KDTree(len(a))
        for i,p in enumerate(a): tree.insert(p, i)
        tree.balance()
        return float(np.percentile([tree.find(p)[2] for p in b], 95)) / scale
    errors = [max(distance(a,b),distance(b,a)) for a,b in zip(reference,poses)]
    box_error = float(np.max(np.abs(refbounds-bounds))) / scale
    print(f'{label}: worst sampled surface p95={max(errors):.2%}; bounds delta={box_error:.2%}', flush=True)
    # Conservative gross-deformation gate, not a guarantee of perfect joint motion.
    if max(errors) > .05 or box_error > .08:
        raise RuntimeError(f'{label}: geometry/pose differs too much from original FBX')


def save_inspection_scene(rig, mesh, bounds, lo, hi, output):
    import bpy
    import numpy as np
    from mathutils import Euler, Vector
    scene = bpy.context.scene
    scene.frame_start=math.floor(lo)
    scene.frame_end=math.ceil(hi)
    at_frame(scene,lo)
    for bone in rig.pose.bones: bone.custom_shape=None
    rig.show_in_front=False
    bpy.ops.object.select_all(action='DESELECT')
    mesh.select_set(True)
    bpy.context.view_layer.objects.active=mesh
    center=Vector((bounds[0,0]+bounds[0,1])/2)
    diagonal=float(np.linalg.norm(bounds[0,1]-bounds[0,0]))
    for screen in bpy.data.screens:
        for area in screen.areas:
            if area.type=='VIEW_3D':
                space=area.spaces.active
                space.overlay.show_overlays=False
                space.shading.type='MATERIAL'
                space.region_3d.view_location=center
                space.region_3d.view_distance=max(diagonal*1.7,.01)
                space.region_3d.view_rotation=Euler((math.pi/2,0,0)).to_quaternion()
                space.region_3d.view_perspective='ORTHO'
    bpy.ops.file.pack_all()
    bpy.ops.wm.save_as_mainfile(filepath=str(output))


def worker(mode, cfg):
    import bpy
    import numpy as np
    c = json.loads(Path(cfg).read_text())
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    scene.render.fps = 30
    scene.render.fps_base = 1.0
    if mode == 'build':
        bpy.ops.import_scene.fbx(filepath=c['source'])
        rig, mesh = get_character()
        weights(mesh, rig)
        lo,hi = clip_range(rig)
        fps = scene.render.fps / scene.render.fps_base
        poses, bounds, motion = snapshot(rig,mesh)
        diag = float(np.linalg.norm(bounds[0,1]-bounds[0,0]))
        if motion <= max(diag*1e-6,1e-9):
            raise RuntimeError('Source animation does not move mesh')
        np.savez(c['reference'], poses=poses, bounds=bounds)
        bones = sorted(b.name for b in rig.data.bones)
        images = any(m and m.node_tree and any(n.type=='TEX_IMAGE' and n.image for n in m.node_tree.nodes) for m in mesh.data.materials)
        Path(c['meta']).write_text(json.dumps(dict(fps=scene.render.fps, fps_base=scene.render.fps_base,
            duration=(hi-lo)/fps, bones=bones, motion=motion, images=images)))
        print(f'Source: {triangle_count(mesh):,} triangles, {len(bones)} bones, {hi-lo:g} frame intervals, {fps:g} FPS; world motion={motion:g}', flush=True)
        if not c['no_decimate']:
            rig.data.pose_position = 'REST'
            bpy.context.view_layer.update()
            optimize(mesh,rig,c['triangles'],c.get('weld_seams',False))
            weights(mesh,rig,normalize=True)
            rig.data.pose_position = 'POSE'
            bpy.context.view_layer.update()
        elif weights(mesh,rig):
            print('Conversion only: exporter will retain the strongest four influences', flush=True)
        new_poses,new_bounds,new_motion = snapshot(rig,mesh)
        compare(poses,bounds,new_poses,new_bounds,'Before export')
        scene.frame_start = math.floor(lo)
        scene.frame_end = math.ceil(hi)
        at_frame(scene,lo)
        status = bpy.ops.export_scene.gltf(filepath=c['glb'], export_format='GLB',
            export_apply=False, export_animations=True, export_skins=True,
            export_force_sampling=True, export_frame_range=False,
            export_anim_slide_to_zero=True, export_all_influences=False,
            export_materials='EXPORT', export_texcoords=True, export_normals=True)
        if 'FINISHED' not in status: raise RuntimeError('GLB export failed')
    else:
        meta = json.loads(Path(c['meta']).read_text())
        scene.render.fps = meta['fps']
        scene.render.fps_base = meta['fps_base']
        bpy.ops.import_scene.gltf(filepath=c['glb'], disable_bone_shape=True)
        rig, mesh = get_character()
        if sorted(b.name for b in rig.data.bones) != meta['bones']:
            raise RuntimeError('Bone names changed on GLB round trip')
        weights(mesh,rig)
        if meta['images'] and not any(m and m.node_tree and any(n.type=='TEX_IMAGE' and n.image for n in m.node_tree.nodes) for m in mesh.data.materials):
            raise RuntimeError('Image texture lost on GLB round trip')
        lo,hi = clip_range(rig)
        duration = (hi-lo)/(scene.render.fps/scene.render.fps_base)
        if abs(duration-meta['duration']) > 1.1/(scene.render.fps/scene.render.fps_base):
            raise RuntimeError('Animation duration changed on GLB round trip')
        poses,bounds,motion = snapshot(rig,mesh)
        with np.load(c['reference']) as ref:
            compare(ref['poses'],ref['bounds'],poses,bounds,'After GLB reimport')
        if motion <= max(meta['motion']*.05,1e-9):
            raise RuntimeError('GLB lost most of the source mesh motion')
        print(f'GLB: {triangle_count(mesh):,} triangles, {len(rig.data.bones)} bones; world motion={motion:g}', flush=True)
        if not c['no_decimate'] and triangle_count(mesh)>c['triangles']*1.05:
            raise RuntimeError('GLB exceeds triangle budget by >5%')
        if c['blend']:
            save_inspection_scene(rig, mesh, bounds, lo, hi, c['blend'])
        print('PASS: binding, weights, duration and sampled world-space poses', flush=True)


if __name__ == '__main__':
    try:
        if '--' in sys.argv and sys.argv[sys.argv.index('--')+1:sys.argv.index('--')+2] == ['--worker']:
            i=sys.argv.index('--')
            worker(sys.argv[i+2],sys.argv[i+3])
        else:
            cli()
    except subprocess.CalledProcessError as e:
        sys.exit(f'Blender validation/build failed (exit {e.returncode}); no new GLB published.')
