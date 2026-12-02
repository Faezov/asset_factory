"""Compare canonical mesh, rest rig, actions and source image payloads with the saved outfit."""
import hashlib
import json
from pathlib import Path
import struct
import sys

import bpy
import numpy as np


def digest(parts):
    h=hashlib.sha256()
    for part in parts:
        if isinstance(part,str): part=part.encode()
        elif not isinstance(part,bytes): part=np.asarray(part).tobytes()
        h.update(part)
    return h.hexdigest()


def collections(obj):
    mesh=obj.data
    return digest([np.array([v.co[:] for v in mesh.vertices]),np.array([p.vertices[:] for p in mesh.polygons]),
                   np.array([e.vertices[:] for e in mesh.edges]),np.array([l.uv[:] for l in mesh.uv_layers.active.data]),
                   np.array([(v.index,g.group,g.weight) for v in mesh.vertices for g in v.groups
                             if obj.vertex_groups[g.group].name.startswith('mixamorig:')])])


def canonical():
    obj=bpy.context.scene.objects['Human']
    rig=bpy.context.scene.objects['Human.rig']
    joints=[]
    for b in rig.data.bones:
        joints.extend([b.name,b.parent.name if b.parent else '',np.asarray(b.matrix_local),b.tail_local[:]])
    actions={}
    for a in bpy.data.actions:
        data=[]
        for layer in a.layers:
            for strip in layer.strips:
                for bag in strip.channelbags:
                    for fc in bag.fcurves:
                        data.extend([fc.data_path,str(fc.array_index),str(fc.extrapolation)])
                        for k in fc.keyframe_points:
                            data.extend([k.co[:],k.handle_left[:],k.handle_right[:],k.interpolation])
        actions[a.name]=digest(data)
    skin=next(n.image for n in obj.active_material.node_tree.nodes if n.type=='TEX_IMAGE')
    return dict(body=collections(obj),bones=digest(joints),actions=actions,
                body_material=obj.active_material.name,skin_texture=digest([skin.packed_file.data]),
                body_transform=digest([np.asarray(obj.matrix_world)]),rig_transform=digest([np.asarray(rig.matrix_world)]))


def main():
    root=Path(__file__).resolve().parents[2]
    fit=Path(sys.argv[sys.argv.index('--')+1]).resolve()
    out=Path(sys.argv[sys.argv.index('--')+2]).resolve()
    bpy.ops.wm.open_mainfile(filepath=str(root/'generated/hybrid_male.blend'))
    original=canonical()
    bpy.ops.wm.open_mainfile(filepath=str(fit))
    actual=canonical()
    if original!=actual:
        raise RuntimeError('Canonical mismatch: '+str([k for k in original if original[k]!=actual[k]]))
    armor=bpy.context.scene.objects['Equipment.LeatherArmor']
    rig=bpy.context.scene.objects['Human.rig']
    assert armor.parent==rig and armor.modifiers[0].object==rig
    armor.data.calc_loop_triangles()
    weights=np.array([sum(g.weight for g in v.groups) for v in armor.data.vertices])
    used=sorted({armor.vertex_groups[g.group].name for v in armor.data.vertices for g in v.groups if g.weight>0})
    maximum=max(len(v.groups) for v in armor.data.vertices)
    assert maximum<=4 and np.allclose(weights,1,atol=1e-6)
    assert all(n.rsplit(':',1)[-1] in ('Hips','Spine','Spine1','Spine2','Neck','LeftShoulder','RightShoulder') for n in used)
    with next((root/'generated').glob('leather_armor_*.glb')).open('rb') as f:
        f.seek(12)
        size,_=struct.unpack('<II',f.read(8))
        doc=json.loads(f.read(size))
        f.read(8)
        binary=f.read()
    source_hashes=[]
    for im in doc['images']:
        v=doc['bufferViews'][im['bufferView']]
        start=v.get('byteOffset',0)
        source_hashes.append(digest([binary[start:start+v['byteLength']]]))
    images={n.image.name:digest([n.image.packed_file.data]) for n in armor.active_material.node_tree.nodes
            if n.type=='TEX_IMAGE' and n.image}
    assert set(source_hashes)==set(images.values())
    report=dict(canonical_sha256=actual,packed_armour_images_sha256=images,rest_bones=len(rig.data.bones),
                armour_vertices=len(armor.data.vertices),armour_triangles=len(armor.data.loop_triangles),
                uv_layers=armor.data.uv_layers.keys(),used_bones=used,max_influences=maximum,
                max_weight_sum_error=float(abs(weights-1).max()),body_modifiers=[m.type for m in bpy.data.objects['Human'].modifiers])
    out.write_text(json.dumps(report,indent=2))
    print('Verified original character, actions, skeleton, four-influence weights and three source textures.')


if __name__=='__main__':
    main()
