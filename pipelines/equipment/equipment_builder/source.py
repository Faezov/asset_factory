"""Inspect an immutable source, weld coincident UV splits and simplify the working copy."""
from pathlib import Path
import json
import sys
import bpy
import bmesh
import numpy as np
from mathutils import Matrix
sys.path.insert(0,str(Path(__file__).resolve().parents[3]))
from pipelines.equipment.equipment_builder.common import draw,load,opt,triangles
from pipelines.equipment.equipment_builder.legs import orient,sections,mesh_edges,gap


def prepare(src,folder,budget,yaw,slot="legs"):
    added=load(src,True)
    ob,=[o for o in added if o.type=='MESH']
    if ob.find_armature() or len(ob.data.materials)!=1 or not ob.data.uv_layers:
        raise ValueError('Source must be one unrigged textured garment mesh with UV0 and one material')
    p=opt.world_vertices(ob);faces=triangles(ob)
    source_orientation=orient
    if slot=="torso":
        from pipelines.equipment.equipment_builder.torso import orient as source_orientation
    q,axes=source_orientation(p,faces,yaw)
    ob.parent=None;ob.matrix_world=Matrix.Identity(4)
    ob.data.vertices.foreach_set('co',np.asarray(q,np.float32).ravel());ob.data.update()
    bpy.context.view_layer.update()
    draw(folder,[ob],'source')
    full_count=len(faces)
    bm=bmesh.new();bm.from_mesh(ob.data)
    bmesh.ops.remove_doubles(bm,verts=list(bm.verts),dist=1e-7)
    bm.to_mesh(ob.data);bm.free()
    mod=ob.modifiers.new('Rest surface simplification','DECIMATE')
    mod.ratio=min(1,(budget*.99)/len(triangles(ob)))
    mod.use_collapse_triangulate=True
    bpy.context.view_layer.objects.active=ob
    bpy.ops.object.modifier_apply(modifier=mod.name)
    ob.name='Reference garment'
    p=opt.world_vertices(ob);f=triangles(ob);levels=np.linspace(.01,.99,51)
    rings=sections(p,mesh_edges(f),levels)
    audit=dict(original_triangles=full_count,proxy_triangles=len(f),orientation=axes,
               section_gap=[[round(float(z),3),round(gap(r),3)] for z,r in zip(levels,rings)],
               bounds=[p.min(0).tolist(),p.max(0).tolist()],material=ob.data.materials[0].name)
    (folder/'inspection.json').write_text(json.dumps(audit,indent=2))
    bpy.ops.wm.save_as_mainfile(filepath=str(folder/'source_proxy.blend'))

if __name__=='__main__':
    src,out,budget,yaw,*slot=sys.argv[sys.argv.index('--')+1:]
    prepare(Path(src).resolve(),Path(out).resolve(),int(budget),float(yaw),*slot)
