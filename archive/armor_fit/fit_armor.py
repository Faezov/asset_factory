#!/usr/bin/env python3
"""Fit a standalone sleeveless Pixal3D torso garment to a hybrid rig in Blender.
Prototype: expects an upright, approximately symmetric, hollow vest/cuirass.
Does not perform mesh surgery, cloth simulation, or automatic body masking.
"""
import argparse, math, sys
from pathlib import Path


def args():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--armor',required=True,type=Path)
    p.add_argument('-o','--output',required=True,type=Path)
    p.add_argument('--triangles',type=int,default=12000)
    p.add_argument('--yaw',type=float,default=0,help='Rotate imported armor about vertical Z, degrees')
    p.add_argument('--clearance',type=float,default=.008,help='Radial clearance as fraction of body height')
    p.add_argument('--scale',type=float,default=1.0,help='Extra horizontal scale')
    p.add_argument('--raise-by',type=float,default=0.,help='Vertical adjustment as fraction of body height')
    p.add_argument('--overwrite',action='store_true')
    return p.parse_args(sys.argv[sys.argv.index('--')+1:] if '--' in sys.argv else None)


def bary(p, a, b, c):
    import numpy as np
    u,v,w=b-a,c-a,p-a
    d=(u@u)*(v@v)-(u@v)**2
    if d<=1e-25: return np.array([1.,0.,0.])
    s=((v@v)*(u@w)-(u@v)*(v@w))/d
    t=((u@u)*(v@w)-(u@v)*(u@w))/d
    q=np.clip([1-s-t,s,t],0,1)
    return q/q.sum()


def main():
    a=args()
    import bpy
    import numpy as np
    from mathutils import Vector, Matrix
    from mathutils.bvhtree import BVHTree
    src=a.armor.expanduser().resolve(); out=a.output.expanduser().resolve()
    original=Path(bpy.data.filepath).resolve()
    if not bpy.data.filepath or not src.is_file() or src.suffix.lower() not in ('.glb','.gltf'): raise ValueError('Open the animated hybrid .blend; supply an existing GLB/GLTF armor')
    if out==original or out.suffix.lower()!='.blend': raise ValueError('Output must be a new .blend')
    if out.exists() and not a.overwrite: raise FileExistsError(out)
    if a.triangles<100 or not 0<=a.clearance<=.04 or not .6<=a.scale<=1.6 or abs(a.raise_by)>.15: raise ValueError('Invalid fitting parameters')
    scene=bpy.context.scene; rig=scene.objects.get('Human.rig'); body=scene.objects.get('Human')
    if not rig or rig.type!='ARMATURE' or not body or body.type!='MESH' or not any(m.type=='ARMATURE' and m.object==rig for m in body.modifiers): raise RuntimeError('Expected hybrid Human + Human.rig')
    if sum(o.type=='ARMATURE' for o in scene.objects)!=1: raise RuntimeError('Expected one original skeleton')
    ad=rig.animation_data
    if not ad or not ad.action: raise RuntimeError('Use hybrid_male.blend with animation active')
    action=ad.action; oldpose=rig.data.pose_position; frame=scene.frame_current; sub=scene.frame_subframe
    def coords(o, mesh=None):
        mesh=mesh or o.data
        arr=np.empty(len(mesh.vertices)*3,np.float32); mesh.vertices.foreach_get('co',arr)
        mat=np.asarray(o.matrix_world,dtype=float); return arr.reshape(-1,3)@mat[:3,:3].T+mat[:3,3]
    def active(o):
        for x in scene.objects: x.select_set(False)
        o.hide_set(False); o.select_set(True); bpy.context.view_layer.objects.active=o
    rig.data.pose_position='REST'; bpy.context.view_layer.update()
    B=coords(body); H=float(np.ptp(B[:,2])); C=a.clearance*H
    if H<=0 or not np.isfinite(B).all(): raise RuntimeError('Invalid body dimensions')
    bones={b.name.rsplit(':',1)[-1]:b for b in rig.data.bones}
    required=['Hips','Spine','Spine1','Spine2','Neck','LeftArm','RightArm']
    if not all(n in bones for n in required): raise RuntimeError('Missing torso bones')
    J={n:np.array(rig.matrix_world@b.head_local) for n,b in bones.items()}
    allowed={bones[n].name for n in ('Hips','Spine','Spine1','Spine2','Neck')}
    index={g.index:g.name for g in body.vertex_groups if g.name in allowed}
    W=np.zeros((len(B),len(allowed))); names=sorted(allowed); col={n:i for i,n in enumerate(names)}
    for v in body.data.vertices:
        for g in v.groups:
            if g.group in index: W[v.index,col[index[g.group]]]=g.weight
    # Restrict collision/weight sampling to torso to avoid fingers and arms.
    body.data.calc_loop_triangles()
    tris=[tuple(t.vertices) for t in body.data.loop_triangles if np.mean(W[list(t.vertices)].sum(1))>.65]
    if not tris: raise RuntimeError('No torso faces found')
    tree=BVHTree.FromPolygons([Vector(v) for v in B],tris,all_triangles=True)
    torso=B[np.unique(tris)]
    z0=J['Hips'][2]+.015*H+a.raise_by*H
    z1=(J['LeftArm'][2]+J['RightArm'][2])/2+.025*H+a.raise_by*H
    if z1-z0<.12*H: raise RuntimeError('Unexpected torso axis; expected upright Z')
    core=torso[(torso[:,2]>=z0)&(torso[:,2]<=z1)]
    if len(core)<20: raise RuntimeError('Insufficient torso samples')
    lo,hi=np.percentile(core[:,:2],[1,99],axis=0)
    center=(lo+hi)/2; size=(hi-lo+2*C)*a.scale
    permanent=set(scene.objects)
    bpy.ops.import_scene.gltf(filepath=str(src))
    imported=[o for o in scene.objects if o not in permanent]
    meshes=[o for o in imported if o.type=='MESH']
    if not meshes or any(o.type=='ARMATURE' for o in imported): raise RuntimeError('Expected a standalone unrigged garment')
    # Flatten imported mesh transforms before joining; retain material slots/UVs.
    for o in meshes:
        world=o.matrix_world.copy(); o.parent=None; o.data=o.data.copy(); o.data.transform(world); o.matrix_world=Matrix.Identity(4)
    active(meshes[0]);
    for o in meshes: o.select_set(True)
    if len(meshes)>1: bpy.ops.object.join()
    armor=bpy.context.view_layer.objects.active
    # Remove non-mesh imports (mesh objects joined above no longer exist).
    for o in list(scene.objects):
        if o not in permanent and o!=armor: bpy.data.objects.remove(o,do_unlink=True)
    armor.name='Equipment.LeatherArmor'; armor.animation_data_clear(); armor.vertex_groups.clear()
    armor.data.transform(Matrix.Rotation(math.radians(a.yaw),4,'Z'))
    armor.data.calc_loop_triangles(); before=len(armor.data.loop_triangles)
    if before>a.triangles:
        mod=armor.modifiers.new('Armor triangle budget','DECIMATE'); mod.ratio=a.triangles/before
        bpy.ops.object.modifier_apply(modifier=mod.name)
    P=coords(armor); low=P.min(0); high=P.max(0); span=high-low
    if min(span)<1e-8: raise RuntimeError('Degenerate armor dimensions')
    Q=(P-low)/span
    Q[:,:2]=(Q[:,:2]-.5)*size+center
    Q[:,2]=z0+Q[:,2]*(z1-z0)
    # Push only intersecting radial samples outward. Leave existing relief and
    # thickness alone where clear. This does not reconstruct missing openings.
    moved=missed=0; largest=0.
    for i,p in enumerate(Q):
        # Slice-local center from canonical body; use global center if sparse.
        near=core[np.abs(core[:,2]-p[2])<.02*H]
        mid=(np.percentile(near[:,:2],5,axis=0)+np.percentile(near[:,:2],95,axis=0))/2 if len(near)>20 else center
        axis=np.array([mid[0],mid[1],p[2]])
        d=p-axis; r=np.linalg.norm(d)
        if r<1e-8: missed+=1; continue
        direction=d/r
        hit,_,_,dist=tree.ray_cast(Vector(axis),Vector(direction),.45*H)
        if hit is None: missed+=1; continue
        # Cap excessive adjustment to avoid exploding filled/capped meshes.
        gap=min(max(float(dist)+C-r,0.),.06*H)
        if gap>1e-8: Q[i]+=gap*direction; moved+=1; largest=max(largest,gap)
    if not np.isfinite(Q).all(): raise RuntimeError('Nonfinite fitted mesh')
    armor.data.vertices.foreach_set('co',Q.astype(np.float32).ravel()); armor.data.update()
    # Bind to original torso weights, interpolated on nearest torso face.
    vg=[armor.vertex_groups.new(name=n) for n in names]; distant=0
    for i,p in enumerate(Q):
        loc,_,ti,dist=tree.find_nearest(Vector(p))
        if ti is None: raise RuntimeError('No weight correspondence')
        tri=np.array(tris[ti]); row=bary(np.array(loc),*B[tri])@W[tri]
        order=np.argsort(row)[-4:]; total=row[order].sum()
        if total<=1e-8: raise RuntimeError('Missing torso weight')
        for j in order:
            if row[j]>1e-8: vg[j].add([i],float(row[j]/total),'REPLACE')
        if dist>.08*H: distant+=1
    armor.parent=rig; armor.matrix_parent_inverse=rig.matrix_world.inverted(); armor.matrix_world=Matrix.Identity(4)
    mod=armor.modifiers.new('Shared skeleton','ARMATURE'); mod.object=rig
    bpy.context.view_layer.update()
    def evaluated(o):
        ev=o.evaluated_get(bpy.context.evaluated_depsgraph_get()); return coords(ev)
    err=float(np.max(np.linalg.norm(evaluated(armor)-Q,axis=1)))
    if err>H*1e-4: raise RuntimeError(f'Rest bind error {err}')
    rig.data.pose_position='POSE'; first=None; motion=0.
    lo,hi=action.frame_range
    for f in np.linspace(lo,hi,5):
        scene.frame_set(math.floor(f),subframe=float(f-math.floor(f))); bpy.context.view_layer.update()
        pts=evaluated(armor)
        if first is None: first=pts.copy()
        else: motion=max(motion,float(np.max(np.linalg.norm(pts-first,axis=1))))
    if not np.isfinite(motion) or motion<H*1e-6: raise RuntimeError('Armor does not follow active clip')
    if rig.animation_data.action!=action: raise RuntimeError('Original action changed')
    rig.data.pose_position=oldpose; scene.frame_set(frame,subframe=sub); active(armor)
    for screen in bpy.data.screens:
        for area in screen.areas:
            if area.type=='VIEW_3D' and area.spaces.active.shading.type=='SOLID': area.spaces.active.shading.color_type='TEXTURE'
    armor.data.calc_loop_triangles()
    print(f'Armor triangles: {before} -> {len(armor.data.loop_triangles)}; moved={moved}/{len(Q)}; missed radial rays={missed}; distant weights={distant}; max push={largest/H:.2%} height')
    print(f'PASS: rest binding error={err:.8g}; animated displacement={motion:.6g}; original body and actions retained')
    print('WARNING: no body mask applied; inspect neck, armholes, caps, and clipping in rest and animated poses')
    bpy.ops.file.pack_all(); out.parent.mkdir(parents=True,exist_ok=True)
    bpy.ops.wm.save_as_mainfile(filepath=str(out),relative_remap=False)
    print('Saved:',out)


if __name__=='__main__': main()
