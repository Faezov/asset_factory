"""Measure rest registration from UV landmarks and posed simplification error in 3D."""
import argparse
import json
import sys
from pathlib import Path
import numpy as np
import bpy
from mathutils.bvhtree import BVHTree

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
from review import array,imported,opt
from character_registration import BASIS, registration


def data(path):
    scene,mesh,rig=imported(path)
    if rig:
        rig.data.pose_position='REST'
        bpy.context.view_layer.update()
    rest=opt.world_vertices(mesh)
    mesh.data.calc_loop_triangles()
    tri=array(mesh.data.loop_triangles,'vertices',3,np.int32)
    poses=[rest]
    if rig:
        rig.data.pose_position='POSE'
        lo,hi=opt.clip_range(rig)
        for t in [.10,.36,.62,.86]:
            opt.at_frame(scene,lo+(hi-lo)*t)
            poses.append(opt.world_vertices(mesh))
    return tri,poses


def align():
    doc = registration(HERE/'source.glb', HERE/'walking.fbx')
    matrix = np.asarray(doc['glb_root_matrix']).reshape(4,4).T
    rotation = (BASIS @ matrix @ BASIS.T)[:3,:3].T
    for name,path,fix in [('input_motion',HERE.parents[1]/'animations/walking.fbx',False),('mia',HERE/'walking.fbx',True)]:
        bpy.ops.wm.read_factory_settings(use_empty=True)
        scene=bpy.context.scene
        scene.render.fps=30
        bpy.ops.import_scene.fbx(filepath=str(path))
        rig=next(o for o in scene.objects if o.type=='ARMATURE')
        lo,hi=opt.clip_range(rig)
        out=[]
        for t in np.linspace(0,1,16):
            opt.at_frame(scene,lo+(hi-lo)*t)
            bones={b.name.split(':')[-1]:b for b in rig.pose.bones}
            axis=np.asarray(rig.matrix_world@bones['Neck'].head)-np.asarray(rig.matrix_world@bones['Hips'].head)
            angle=lambda v:float(np.degrees(np.arctan2(-v[1],v[2])))
            out.append([angle(axis),angle(axis@rotation) if fix else angle(axis)])
        doc[name+'_mean_trunk_lean_deg']=np.mean(out,axis=0).tolist()
    (HERE/'alignment.json').write_text(json.dumps(doc,indent=2));print(doc)


def sample(tri,pos,rng,n=6500):
    t=pos[tri]
    area=np.linalg.norm(np.cross(t[:,1]-t[:,0],t[:,2]-t[:,0]),axis=1)
    face=tri[rng.choice(len(tri),p=area/area.sum(),size=n)]
    w=rng.random((n,2));k=w.sum(1)>1;w[k]=1-w[k]
    return face,np.column_stack((1-w.sum(1),w))


def compare(files):
    tref,reference=data(HERE/'walking.fbx')
    h=np.ptp(reference[0][:,2])
    rng=np.random.default_rng(542)
    refidx,refw=sample(tref,reference[0],rng)
    models={p.stem:data(p) for p in files}
    results={key:[] for key in models}
    for i,ref in enumerate(reference):
        tree=BVHTree.FromPolygons(ref.tolist(),tref.tolist(),all_triangles=True)
        refpts=np.einsum('ij,ijk->ik',refw,ref[refidx])
        for key,(tri,poses) in models.items():
            pos=poses[i]; idx,w=sample(tri,pos,np.random.default_rng(789))
            pts=np.einsum('ij,ijk->ik',w,pos[idx])
            dst=BVHTree.FromPolygons(pos.tolist(),tri.tolist(),all_triangles=True)
            forward=np.array([dst.find_nearest(v)[3] for v in refpts])
            reverse=np.array([tree.find_nearest(v)[3] for v in pts])
            results[key].append(dict(p95_pct_height=100*float(max(np.percentile(forward,95),np.percentile(reverse,95)))/h,
                                     p99_pct_height=100*float(max(np.percentile(forward,99),np.percentile(reverse,99)))/h))
    (HERE/'surfaces.json').write_text(json.dumps(results,indent=2))
    print({k:max(i['p95_pct_height'] for i in v) for k,v in results.items()})

if __name__=='__main__':
    args=sys.argv[sys.argv.index('--')+1:]
    if args==['align']:align()
    else: compare([Path(p).resolve() for p in args])
