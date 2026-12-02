"""Match MPFB arm directions to a Pixal3D/MIA rest skeleton.

Run with Blender, loading the original unclothed MPFB .blend, not wrap_pair.blend.
Requires prepare_wrap.py (the previous alignment script) in the same directory.
Outputs a geometry-only wrapping preview; never saves changes to either input.
"""
import json
import sys
from pathlib import Path

import bpy
import numpy as np
from mathutils import Matrix, Vector
from mathutils.bvhtree import BVHTree

sys.path.insert(0, str(Path(__file__).resolve().parent))
from prepare_wrap import arguments, rig_and_mesh, joints, similarity, extract, angle

CORE = ('Hips', 'Spine', 'Spine1', 'Spine2', 'Neck', 'Head',
        'LeftUpLeg', 'RightUpLeg', 'LeftLeg', 'RightLeg', 'LeftFoot', 'RightFoot')
SEGMENTS = tuple((side + a, side + b) for side in ('Left', 'Right')
                 for a, b in (('Arm', 'ForeArm'), ('ForeArm', 'Hand')))


def pose_joints(rig):
    return {b.name.rsplit(':', 1)[-1]: np.array(rig.matrix_world @ b.head, dtype=float)
            for b in rig.pose.bones}


def pose_bone_map(rig):
    result = {}
    for bone in rig.pose.bones:
        name = bone.name.rsplit(':', 1)[-1]
        if name in result:
            raise RuntimeError(f'Ambiguous bone name: {name}')
        result[name] = bone
    return result


def align_segment(rig, bones, start, end, desired_world):
    """Rotate a segment about its joint in armature space, without scaling it."""
    pb, child = bones[start], bones[end]
    if child.parent != pb:
        raise RuntimeError(f'{end} is not a direct child of {start}')
    if any(not c.mute and c.influence > 0 for c in pb.constraints):
        raise RuntimeError(f'Active constraints on {pb.name}; use a clean template')
    current = child.head - pb.head
    desired = rig.matrix_world.to_3x3().inverted() @ Vector(desired_world)
    if min(current.length, desired.length) < 1e-8:
        raise RuntimeError(f'Degenerate segment: {start} -> {end}')
    q = current.normalized().rotation_difference(desired.normalized())
    head = pb.head.copy()
    m = q.to_matrix().to_4x4() @ pb.matrix.copy()
    m.translation = head
    # Convert the desired armature-space matrix into local pose channels.
    kwargs = {}
    if pb.parent:
        kwargs = dict(parent_matrix=pb.parent.matrix.copy(),
                      parent_matrix_local=pb.parent.bone.matrix_local.copy())
    pb.matrix_basis = pb.bone.convert_local_to_pose(
        m, pb.bone.matrix_local, invert=True, **kwargs)
    bpy.context.view_layer.update()


def coordinates(mesh):
    values = np.empty(len(mesh.vertices) * 3, dtype=np.float32)
    mesh.vertices.foreach_get('co', values)
    return values.reshape(-1, 3)


def ids(mesh):
    attr = mesh.attributes.get('template_vertex_id')
    if attr is None or attr.domain != 'POINT' or attr.data_type != 'INT':
        raise RuntimeError('Template vertex ID attribute was lost during evaluation')
    values = np.empty(len(mesh.vertices), dtype=np.int32)
    attr.data.foreach_get('value', values)
    if len(np.unique(values)) != len(values):
        raise RuntimeError('Template IDs are not unique (unexpected topology modifier?)')
    return values


def check_topology(rest, posed):
    if not np.array_equal(ids(rest), ids(posed)):
        raise RuntimeError('Template vertex correspondence changed')
    for attr, prop, width in [('edges', 'vertices', 2), ('loops', 'vertex_index', 1),
                              ('polygons', 'loop_total', 1)]:
        a, b = getattr(rest, attr), getattr(posed, attr)
        if len(a) != len(b):
            raise RuntimeError(f'Template {attr} count changed')
        x = np.empty(len(a) * width, dtype=np.int32)
        y = np.empty_like(x)
        a.foreach_get(prop, x)
        b.foreach_get(prop, y)
        if not np.array_equal(x, y):
            raise RuntimeError(f'Template {attr} connectivity changed')
    if list(rest.uv_layers.keys()) != list(posed.uv_layers.keys()):
        raise RuntimeError('Template UV layer names changed')
    for layer in rest.uv_layers:
        a = np.empty(len(layer.data)*2, dtype=np.float32)
        b = np.empty_like(a)
        layer.data.foreach_get('uv', a)
        posed.uv_layers[layer.name].data.foreach_get('uv', b)
        if not np.array_equal(a, b):
            raise RuntimeError('Template UV coordinates changed')


def distance_summary(tree, mesh, height):
    d = []
    for v in mesh.vertices:
        _, _, _, distance = tree.find_nearest(v.co)
        if distance is None:
            raise RuntimeError('Nearest surface query failed')
        d.append(distance)
    return {f'p{p}_pct_height': float(np.percentile(d, p)*100/height) for p in (50, 95)}


def main():
    args = arguments()
    target_path, output = args.target.resolve(), args.output.resolve()
    template_path = Path(bpy.data.filepath).resolve()
    if not bpy.data.filepath or not template_path.is_file():
        raise RuntimeError('Load the original MPFB template .blend first')
    if output.suffix.lower() != '.blend' or target_path.suffix.lower() != '.blend':
        raise ValueError('Use .blend input and output files')
    if output in (target_path, template_path) or target_path == template_path:
        raise ValueError('Use three different files')
    if output.exists() and not args.overwrite:
        raise FileExistsError(f'{output} exists; use --overwrite')
    if not target_path.is_file():
        raise FileNotFoundError(target_path)
    scene = bpy.context.scene
    tr, tm = rig_and_mesh(list(scene.objects), 'Human')
    if any(m.type == 'MASK' and m.name.startswith('Delete.') for m in tm.modifiers):
        raise RuntimeError('Use an undressed MPFB template')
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
    names = [n for n in CORE if n in a and n in b]
    if len(names) < 6:
        raise RuntimeError(f'Insufficient shared core landmarks: {names}')
    required = {n for seg in SEGMENTS for n in seg}
    missing = sorted(required - (a.keys() & b.keys()))
    if missing:
        raise RuntimeError(f'Missing arm landmarks: {missing}')
    X, Y = np.array([b[n] for n in names]), np.array([a[n] for n in names])
    s, r, t = similarity(X, Y)
    aligned = {n: s*r @ p + t for n, p in b.items()}
    T = np.eye(4)
    T[:3, :3], T[:3, 3] = s*r, t
    deps = bpy.context.evaluated_depsgraph_get()
    rest = extract(tm, 'Template_rest_surface', deps)
    target = extract(sm, 'Pixal_surface', deps)
    target.transform(Matrix(T.tolist()))
    height = float(np.ptp(coordinates(rest)[:, 2]))
    if height <= 0 or not np.isfinite(height):
        raise RuntimeError('Invalid template height')
    print(f'Template: {len(rest.vertices):,} visible vertices; target: {len(target.vertices):,} vertices')
    print(f'Global similarity scale: {s:.6f}')
    rmse = np.sqrt(np.mean(np.sum((X @ (s*r).T + t - Y)**2, axis=1)))
    print(f'Core landmark RMSE: {100*rmse/height:.2f}% of height')

    # Use the clean template skeleton, not the imported walk animation.
    tr.animation_data_clear()
    for pb in tr.pose.bones:
        pb.matrix_basis = Matrix.Identity(4)
    tr.data.pose_position = 'POSE'
    bpy.context.view_layer.update()
    bones = pose_bone_map(tr)
    before = pose_joints(tr)
    for start, end in SEGMENTS:
        align_segment(tr, bones, start, end, aligned[end] - aligned[start])
    after = pose_joints(tr)
    report = {}
    for start, end in SEGMENTS:
        desired = aligned[end] - aligned[start]
        initial, final = before[end] - before[start], after[end] - after[start]
        old, new = angle(initial, desired), angle(final, desired)
        length_change = abs(np.linalg.norm(final)/np.linalg.norm(initial)-1)
        print(f'{start:14s} -> {end:14s}: {old:6.2f} deg -> {new:6.2f} deg; length change {100*length_change:.4f}%')
        if not np.isfinite(new) or new > 1.0 or length_change > .005:
            raise RuntimeError(f'Pose match failed for {start}; check rig transforms')
        report[start] = dict(before_deg=old, after_deg=new, length_change_pct=100*length_change)

    deps = bpy.context.evaluated_depsgraph_get()
    posed = extract(tm, 'Template_pose_matched_surface', deps)
    check_topology(rest, posed)
    displacement = np.linalg.norm(coordinates(posed)-coordinates(rest), axis=1)
    if not np.isfinite(displacement).all():
        raise RuntimeError('Non-finite mesh coordinates')
    if max(v['before_deg'] for v in report.values()) > 5 and displacement.max() < .005*height:
        raise RuntimeError('Bones moved but mesh did not follow')
    print('PASS: vertex IDs, mesh connectivity and UVs preserved')
    print(f'Maximum vertex displacement: {100*displacement.max()/height:.2f}% of height')
    tree = BVHTree.FromPolygons([v.co.copy() for v in target.vertices],
                               [tuple(p.vertices) for p in target.polygons])
    d0, d1 = distance_summary(tree, rest, height), distance_summary(tree, posed, height)
    print('Template-to-target nearest surface distance (% of height):')
    print(f"  median: {d0['p50_pct_height']:.2f} -> {d1['p50_pct_height']:.2f}")
    print(f"  p95:    {d0['p95_pct_height']:.2f} -> {d1['p95_pct_height']:.2f}")
    # Record pose transforms for the next stage, before removing the rig objects.
    metadata = dict(template=str(template_path), target=str(target_path),
                    target_to_template=T.tolist(), segments=report,
                    distance_before=d0, distance_after=d1,
                    template_rig_world=[list(row) for row in tr.matrix_world],
                    rest_bone_matrices={p.name:[list(row) for row in p.bone.matrix_local] for p in tr.pose.bones},
                    posed_bone_matrices={p.name:[list(row) for row in p.matrix] for p in tr.pose.bones})
    for o in list(scene.objects):
        bpy.data.objects.remove(o, do_unlink=True)
    for name, mesh, wire, color in [
            ('Template_MPFb', posed, True, (.12,.55,1,1)),
            ('Target_Pixal3D', target, False, (.65,.5,.36,1))]:
        obj = bpy.data.objects.new(name, mesh)
        scene.collection.objects.link(obj)
        obj.color = color
        obj.display_type = 'WIRE' if wire else 'SOLID'
        obj.show_in_front = wire
        obj.select_set(wire)
        if wire:
            bpy.context.view_layer.objects.active = obj
    text = bpy.data.texts.new('pose_match_report.json')
    text.write(json.dumps(metadata, indent=2))
    for screen in bpy.data.screens:
        for area in screen.areas:
            if area.type == 'VIEW_3D':
                area.spaces.active.shading.color_type = 'OBJECT'
    output.parent.mkdir(parents=True, exist_ok=True)
    bpy.ops.wm.save_as_mainfile(filepath=str(output))
    print('Saved pose-matched pair:', output)
    print('PASS: arm directions matched; no non-rigid wrapping or input-file modifications')
    print('Note: wrist twist, finger positions, leg pose and limb proportions are not matched in this pass.')


if __name__ == '__main__':
    main()
