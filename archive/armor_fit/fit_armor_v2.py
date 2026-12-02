#!/usr/bin/env python3
"""Shape-preserving torso armor fitting, v2. Run inside Blender.
Expects an upright, approximately symmetric, hollow sleeveless cuirass.
Uses radial clearance and conservative optional masking, not cloth simulation.
"""
import argparse, math, sys
from pathlib import Path


def args():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--armor',required=True,type=Path)
    p.add_argument('-o','--output',required=True,type=Path)
    p.add_argument('--triangles',type=int,default=12000)
    p.add_argument('--yaw',type=float,default=0,help='Rotate imported armor about vertical Z, degrees')
    p.add_argument('--clearance',type=float,default=.006,help='Radial clearance as fraction of body height')
    p.add_argument('--scale',type=float,default=1.0,help='Extra horizontal scale')
    p.add_argument('--raise-by',type=float,default=0.,help='Vertical adjustment as fraction of body height')
    p.add_argument('--mask',action='store_true',help='Add reversible conservative torso mask')
    p.add_argument('--max-push',type=float,default=.035,help='Maximum local displacement, fraction of body height')
    p.add_argument('--mask-inset',type=float,default=.025,help='Keep clear of top and bottom garment boundaries')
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


def spread_push(push, edges, rounds=8, decay=.76):
    """Propagate positive clearance demands without moving clear vertices inward."""
    import numpy as np
    x=push.copy()
    if len(edges):
        u,v=edges.T
        for _ in range(rounds):
            y=x.copy()
            np.maximum.at(y,u,decay*x[v]); np.maximum.at(y,v,decay*x[u])
            x=y
    return x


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
    if a.triangles<100 or not 0<=a.clearance<=.04 or not .6<=a.scale<=1.6 or abs(a.raise_by)>.15 or not 0<=a.max_push<=.08 or not 0<=a.mask_inset<=.08: raise ValueError('Invalid fitting parameters')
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
    z0=J['Hips'][2]-.015*H+a.raise_by*H
    z1=J['Neck'][2]+.012*H+a.raise_by*H
    if z1-z0<.12*H: raise RuntimeError('Unexpected torso axis; expected upright Z')
    core=torso[(torso[:,2]>=z0)&(torso[:,2]<=z1)]
    if len(core)<20: raise RuntimeError('Insufficient torso samples')
    lo,hi=np.percentile(core[:,:2],[1,99],axis=0)
    center=(lo+hi)/2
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
    # Uniform fit by height, then a single horizontal expansion factor.
    # Unlike independent XYZ scaling, this preserves the garment aspect ratio.
    uniform=(z1-z0)/span[2]
    Q=(P-(low+high)/2)*uniform
    Q[:,:2]+=center
    Q[:,2]+=(z0+z1)/2
    # Smooth centerline estimated from overlapping torso slices.
    levels=np.linspace(z0,z1,25)
    mids=[]
    for z in levels:
        near=torso[np.abs(torso[:,2]-z)<.03*H]
        mids.append((np.percentile(near[:,:2],5,axis=0)+np.percentile(near[:,:2],95,axis=0))/2 if len(near)>20 else center)
    mids=np.array(mids)
    def axis_at(z):
        return np.array([np.interp(z,levels,mids[:,0]),np.interp(z,levels,mids[:,1]),z])
    def demands(points):
        needs=np.zeros(len(points)); directions=np.zeros_like(points); ratios=[]; misses=0; central=0
        for i,p in enumerate(points):
            axis=axis_at(p[2]); d=p-axis; r=np.linalg.norm(d)
            if r<.015*H: central+=1; continue
            direction=d/r; directions[i]=direction
            hit,_,_,dist=tree.ray_cast(Vector(axis),Vector(direction),.45*H)
            if hit is None: misses+=1; continue
            gap=float(dist)+C-r
            needs[i]=max(gap,0.)
            ratios.append((float(dist)+C)/r)
        return needs,directions,ratios,misses,central
    _,_,ratios,_,_=demands(Q)
    # A bounded global horizontal scale reduces extreme local warping.
    global_scale=float(np.clip(np.percentile(ratios,90),1.,1.35)) if ratios else 1.
    global_scale*=a.scale
    Q[:,:2]=(Q[:,:2]-center)*global_scale+center
    baseline=Q.copy()
    need,directions,_,missed,central=demands(Q)
    edges=np.array([tuple(e.vertices) for e in armor.data.edges],dtype=int).reshape(-1,2)
    push=spread_push(np.minimum(need,a.max_push*H),edges)
    Q+=push[:,None]*directions
    moved=int(np.count_nonzero(push>1e-8)); largest=float(push.max(initial=0))
    residual,_,_,_,_=demands(Q)
    print(f'Global horizontal expansion: {global_scale:.3f}; residual radial clearance deficit > 1mm per m: {np.count_nonzero(residual>.001*H)}/{len(Q)}; near-axis vertices (possible caps): {central}')
    if len(edges):
        u,v=edges.T
        lengths=np.linalg.norm(baseline[u]-baseline[v],axis=1)
        good=lengths>1e-8*H
        stretch=np.linalg.norm(Q[u]-Q[v],axis=1)[good]/lengths[good]
        if len(stretch): print(f'Local fit edge stretch p95={np.percentile(stretch,95):.3f}x; >2x={np.count_nonzero(stretch>2)}')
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
    # Triangle intersection counts are diagnostic, not a guarantee of clearance.
    def overlap_count():
        dg=bpy.context.evaluated_depsgraph_get()
        # FromObject uses local coordinates; build world-space trees explicitly.
        def world_tree(obj):
            ev=obj.evaluated_get(dg); mesh=ev.to_mesh()
            try:
                mesh.calc_loop_triangles()
                return BVHTree.FromPolygons([Vector(v) for v in coords(ev,mesh)], [tuple(t.vertices) for t in mesh.loop_triangles],all_triangles=True)
            finally: ev.to_mesh_clear()
        return len(world_tree(body).overlap(world_tree(armor)))
    print('Rest intersecting triangle pairs:',overlap_count())
    rig.data.pose_position='POSE'; first=None; motion=0.; collisions=[]
    lo,hi=action.frame_range
    for f in np.linspace(lo,hi,5):
        scene.frame_set(math.floor(f),subframe=float(f-math.floor(f))); bpy.context.view_layer.update()
        pts=evaluated(armor)
        collisions.append(overlap_count())
        if first is None: first=pts.copy()
        else: motion=max(motion,float(np.max(np.linalg.norm(pts-first,axis=1))))
    if not np.isfinite(motion) or motion<H*1e-6: raise RuntimeError('Armor does not follow active clip')
    print('Active clip sampled intersection pairs:',collisions)
    if rig.animation_data.action!=action: raise RuntimeError('Original action changed')
    # Keep skin intact. Optional mask only covers strongly torso-weighted
    # vertices away from garment ends, using outermost radial armor hits.
    if a.mask:
        rig.data.pose_position='REST'; bpy.context.view_layer.update()
        armor.data.calc_loop_triangles()
        at=BVHTree.FromPolygons([Vector(v) for v in Q],[tuple(t.vertices) for t in armor.data.loop_triangles],all_triangles=True)
        covered=np.zeros(len(B),dtype=bool)
        for i,p in enumerate(B):
            if W[i].sum()<.9 or not z0+a.mask_inset*H<p[2]<z1-a.mask_inset*H: continue
            axis=axis_at(p[2]); d=p-axis; r=np.linalg.norm(d)
            if r<.015*H or r>.4*H: continue
            direction=d/r; far=.5*H
            hit,_,_,dist=at.ray_cast(Vector(axis+direction*far),Vector(-direction),far)
            if hit is not None and -.018*H <= (far-float(dist))-r <= .07*H: covered[i]=True
        # Erode the mask at its boundaries so armholes and neckline are safer.
        safe=covered.copy()
        for e in body.data.edges:
            u,v=e.vertices
            if not covered[u] or not covered[v]: safe[u]=safe[v]=False
        ids=np.flatnonzero(safe).tolist()
        if ids:
            vg=body.vertex_groups.new(name='Cover.LeatherArmor'); vg.add(ids,1.,'REPLACE')
            mask=body.modifiers.new('Hide under LeatherArmor','MASK'); mask.vertex_group=vg.name; mask.invert_vertex_group=True
        print(f'Optional mask: {len(ids)} body vertices hidden; toggle modifier to restore')
    rig.data.pose_position=oldpose; scene.frame_set(frame,subframe=sub); active(armor)
    for screen in bpy.data.screens:
        for area in screen.areas:
            if area.type=='VIEW_3D' and area.spaces.active.shading.type=='SOLID': area.spaces.active.shading.color_type='TEXTURE'
    armor.data.calc_loop_triangles()
    print(f'Armor triangles: {before} -> {len(armor.data.loop_triangles)}; moved={moved}/{len(Q)}; missed radial rays={missed}; distant weights={distant}; max push={largest/H:.2%} height')
    print(f'PASS: rest binding error={err:.8g}; animated displacement={motion:.6g}; original body and actions retained')
    print('WARNING: inspect neck, armholes, caps, and clipping in all clips; radial fit and mask are approximate')
    bpy.ops.file.pack_all(); out.parent.mkdir(parents=True,exist_ok=True)
    bpy.ops.wm.save_as_mainfile(filepath=str(out),relative_remap=False)
    print('Saved:',out)


if __name__=='__main__': main()
