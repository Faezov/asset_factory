"""Compare signed skin clearance, contact, and edge deformation on evaluated meshes."""
import argparse
import json
import sys
from pathlib import Path
import bpy
import numpy as np
from mathutils.bvhtree import BVHTree


def read(mesh, attr, key, width, dtype):
    collection = getattr(mesh, attr)
    data = np.empty(len(collection)*width,dtype)
    collection.foreach_get(key,data)
    return data.reshape(-1,width)


def geometry(obj):
    ev = obj.evaluated_get(bpy.context.evaluated_depsgraph_get())
    mesh = ev.data
    pos = read(mesh,'vertices','co',3,np.float32)
    m = np.asarray(ev.matrix_world)
    pos = pos@m[:3,:3].T+m[:3,3]
    mesh.calc_loop_triangles()
    tri = read(mesh,'loop_triangles','vertices',3,np.int32)
    return pos,tri


def write(path, data):
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(data,indent=2,allow_nan=False))


def tree(points,tri):
    return BVHTree.FromPolygons(points.tolist(),tri.tolist(),all_triangles=True)


def measure(tag, every_frame):
    scene = bpy.context.scene
    body, rig = scene.objects['Human'],scene.objects['Human.rig']
    armor = next(o for o in scene.objects if o.type=='MESH' and o!=body)
    rig.data.pose_position='REST'
    bpy.context.view_layer.update()
    rest, fac = geometry(armor)
    rng = np.random.default_rng(310)
    poly = rest[fac]
    area = np.linalg.norm(np.cross(poly[:,1]-poly[:,0],poly[:,2]-poly[:,0]),axis=1)*.5
    picked = rng.choice(len(fac),size=4500,p=area/area.sum())
    uv = rng.uniform(size=(len(picked),2))
    uv[uv.sum(1)>1] = 1-uv[uv.sum(1)>1]
    weights = np.column_stack((1-uv.sum(1),uv))
    def surface(pos):
        return np.einsum('ij,ijk->ik',weights,pos[fac[picked]])
    rest_samples = surface(rest)
    edges = read(armor.data,'edges','vertices',2,np.int32)
    E = np.linalg.norm(rest[edges[:,0]]-rest[edges[:,1]],axis=1)
    edges = edges[E>1e-5]
    E = E[E>1e-5]
    mask = next((m for m in body.modifiers if m.type=='MASK'),None)
    original_mask = mask.show_viewport if mask else False
    result = {'sample_count':len(picked),'frames':{},'vertex_groups':armor.vertex_groups.keys()}
    # Signed samples always use the complete skin, including vertices under any mask.
    regions=['torso','clavicle','upper_arm','forearm_hand','pelvis_leg','neck_head']
    vr=np.zeros((len(body.data.vertices),len(regions)))
    for v in body.data.vertices:
        for g in v.groups:
            n=body.vertex_groups[g.group].name.rsplit(':',1)[-1]
            region = ('forearm_hand' if 'Hand' in n or 'ForeArm' in n else 'upper_arm' if n.endswith('Arm')
                      else 'clavicle' if 'Shoulder' in n else 'pelvis_leg' if any(x in n for x in ('Leg','Foot','Toe'))
                      else 'neck_head' if n in ('Neck','Head') else 'torso')
            vr[v.index,regions.index(region)]+=g.weight
    def frame():
        pos,tri = geometry(armor)
        if mask and original_mask:
            mask.show_viewport=False
            bpy.context.view_layer.update()
        skin,skin_tri = geometry(body)
        bvh = tree(skin,skin_tri)
        garment = tree(pos,tri)
        hits = garment.overlap(bvh)
        crossing = np.unique([i for i,j in hits]).astype(int)
        ds = []
        sr = []
        labels = vr[skin_tri].sum(axis=1).argmax(axis=1)
        for p in surface(pos):
            q,n,idx,d = bvh.find_nearest(p)
            sr.append(labels[idx])
            ds.append(d if (p-q)@np.asarray(n)>=0 else -d)
        ds = np.asarray(ds)*1000
        ratios = np.linalg.norm(pos[edges[:,0]]-pos[edges[:,1]],axis=1)/E
        strain = np.abs(ratios-1)*100
        info=dict(intersect_pairs=len(hits),crossing_rest_area_pct=float(100*area[crossing].sum()/area.sum()),
                  inside_1mm_pct=float(100*np.mean(ds < -1)),p01_gap_mm=float(np.percentile(ds,1)),
                  median_gap_mm=float(np.median(ds)),p95_gap_mm=float(np.percentile(ds,95)),
                  min_gap_mm=float(ds.min()),p99_abs_strain_pct=float(np.percentile(strain,99)),
                  p99_extension_pct=float(np.percentile(ratios-1,99)*100),max_extension_pct=float((ratios.max()-1)*100))
        if mask and original_mask:
            mask.show_viewport=True
            bpy.context.view_layer.update()
            skin,skin_tri=geometry(body)
            info['visible_intersect_pairs']=len(garment.overlap(tree(skin,skin_tri)))
        else:
            info['visible_intersect_pairs']=len(hits)
        info['inside_1mm_by_skin_region_pct']={name:float(np.mean((ds < -1)&(np.asarray(sr)==i))*100) for i,name in enumerate(regions)}
        return info,ds
    result['rest'], ds = frame()
    rest_gap = ds.copy()
    worst = ds.copy()
    rig.data.pose_position='POSE'
    for name in ('idle','walking','running'):
        action = bpy.data.actions[name]
        rig.animation_data.action=action
        rig.animation_data.action_slot=action.slots[0]
        lo,hi = map(int,action.frame_range)
        frames=range(lo,hi+1) if every_frame else np.unique(np.rint(np.linspace(lo,hi,7)).astype(int))
        result['frames'][name]={}
        for f in frames:
            scene.frame_set(int(f))
            info,ds=frame()
            result['frames'][name][str(f)]=info
            worst=np.minimum(worst,ds)
        print(name,'checked',len(frames),'frames',flush=True)
    out=Path(__file__).resolve().parent/tag
    write(out/'metrics.json',result)
    np.savez_compressed(out/'clearance_samples.npz',xyz=rest_samples,rest=rest_gap,worst=worst)
    print(tag,result['rest'],flush=True)


if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('label')
    p.add_argument('--all-frames',action='store_true')
    a=p.parse_args(sys.argv[sys.argv.index('--')+1:])
    measure(a.label,a.all_frames)
