"""Inventory the input scenes and rest-pose world geometry."""
from pathlib import Path
import json
import bpy
import numpy as np

root = Path(__file__).resolve().parents[2]
gen = root / 'generated'
out = root / 'experiments/armor_fit'
results = {}
for tag, path in [('canonical', gen/'hybrid_male.blend'), ('rest', gen/'hybrid_male_rest.blend'),
                  ('baseline', gen/'hybrid_male_armored.blend'), ('v2', gen/'hybrid_male_armored_v2.blend'),
                  ('source', next(gen.glob('leather_armor_*.glb')))]:
    if path.suffix == '.blend':
        bpy.ops.wm.open_mainfile(filepath=str(path))
    else:
        bpy.ops.wm.read_factory_settings(use_empty=True)
        bpy.ops.import_scene.gltf(filepath=str(path))
    scene = bpy.context.scene
    rig = next((o for o in scene.objects if o.type == 'ARMATURE'), None)
    r = results[tag] = dict(objects={}, bones={}, actions={}, images={})
    if rig:
        r['active'] = rig.animation_data.action.name if rig.animation_data and rig.animation_data.action else None
        r['frame'] = scene.frame_current
        rig.data.pose_position = 'REST'
        bpy.context.view_layer.update()
        for b in rig.data.bones:
            r['bones'][b.name] = list(rig.matrix_world @ b.head_local)
    for a in bpy.data.actions:
        r['actions'][a.name] = list(a.frame_range)
    for im in bpy.data.images:
        r['images'][im.name] = [list(im.size), bool(im.packed_file)]
    for o in scene.objects:
        if o.type != 'MESH':
            r['objects'][o.name] = o.type
            continue
        mesh = o.data
        pos = np.empty(len(mesh.vertices)*3, np.float32)
        mesh.vertices.foreach_get('co', pos)
        mat = np.asarray(o.matrix_world)
        pos = pos.reshape(-1,3) @ mat[:3,:3].T + mat[:3,3]
        mesh.calc_loop_triangles()
        t = np.empty(len(mesh.loop_triangles)*3, np.int32)
        mesh.loop_triangles.foreach_get('vertices',t)
        t = t.reshape(-1,3)
        r['objects'][o.name] = dict(bounds=[pos.min(0).tolist(),pos.max(0).tolist()], vertices=len(pos),
            triangles=len(t), materials=[m.name for m in mesh.materials],uv=list(mesh.uv_layers.keys()),
            modifiers=[m.type for m in o.modifiers],groups=list(o.vertex_groups.keys()),matrix=mat.tolist())
        if tag in ('canonical','source'):
            np.savez_compressed(out/(tag+'_geometry.npz'), pos=pos,tri=t)
    print(tag, list(r['objects']), r.get('active'),flush=True)
(out/'inventory.json').write_text(json.dumps(results,indent=2))
