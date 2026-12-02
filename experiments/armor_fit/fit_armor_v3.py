"""Fit the measured Pixal3D cuirass to the animated hybrid male. Run with Blender -b."""
import argparse
import json
import math
import sys
from pathlib import Path

import bpy
import numpy as np
from mathutils import Matrix
from mathutils.kdtree import KDTree
from mathutils.bvhtree import BVHTree

ROOT = Path(__file__).resolve().parents[2]
EXPERIMENTS = ROOT/'experiments/armor_fit'
# Source heights are in the imported mesh's Blender coordinates. The collar and
# armholes are measured landmarks. Each row maps an entire cross-section, so
# buckles, panel relief and the inner lining receive the same continuous field.
# source Z, target Z, width multiplier, depth multiplier, source and target Y axes
SECTIONS = np.array([
    [-.378, .954,.715,.61,-.034,-.024],
    [-.310, .998,.704,.61,-.038,-.030],
    [-.220,1.058,.710,.62,-.066,-.038],
    [-.120,1.123,.722,.62,-.078,-.036],
    [-.040,1.180,.730,.63,-.082,-.030],
    [ .050,1.246,.736,.66,-.100,-.027],
    [ .110,1.287,.720,.68,-.101,-.023],
    [ .170,1.329,.698,.67,-.105,-.017],
    [ .230,1.372,.680,.64,-.112,-.012],
    [ .290,1.415,.680,.62,-.122,-.008],
    [ .350,1.460,.680,.62,-.136,-.009],
    [ .428,1.510,.680,.61,-.150,-.012],
])


def coords(mesh):
    co = np.empty(len(mesh.vertices)*3,np.float32)
    mesh.vertices.foreach_get('co',co)
    return co.reshape(-1,3).astype(float)


def local_curve(x, heights, values):
    """Cubic Hermite interpolation with shared derivatives at section boundaries."""
    ix = np.clip(np.searchsorted(heights,x)-1,0,len(heights)-2)
    length = heights[ix+1]-heights[ix]
    t = np.clip((x-heights[ix])/length,0,1)
    slope = np.gradient(values,heights)
    return ((1-3*t*t+2*t**3)*values[ix]+(3*t*t-2*t**3)*values[ix+1]
            + length*((t-2*t*t+t**3)*slope[ix]+(t**3-t*t)*slope[ix+1]))


def prepare_mesh(source):
    old = set(bpy.context.scene.objects)
    bpy.ops.import_scene.gltf(filepath=str(source),merge_vertices=True)
    new = [o for o in bpy.context.scene.objects if o not in old]
    if len(new)!=1 or new[0].type!='MESH':
        raise ValueError('This fit expects the inspected single-mesh leather cuirass.')
    armor = new[0]
    armor.name = 'Equipment.LeatherArmor'
    armor.data.transform(armor.matrix_world)
    armor.matrix_world = Matrix.Identity(4)
    bpy.context.view_layer.objects.active=armor
    armor.select_set(True)
    armor.data.calc_loop_triangles()
    mod=armor.modifiers.new('Preserve leather relief','DECIMATE')
    mod.ratio=80000/len(armor.data.loop_triangles)
    bpy.ops.object.modifier_apply(modifier=mod.name)
    return armor


def fit(points, iteration):
    # The sagittal plane of the imported garment is turned about 10 degrees.
    x,y,z=points.T
    a=math.radians(-10)
    u=x*math.cos(a)-y*math.sin(a)
    v=x*math.sin(a)+y*math.cos(a)
    height,sx,sy,cy,ty=[local_curve(z,SECTIONS[:,0],col) for col in SECTIONS.T[1:]]
    q=np.column_stack((u*sx,(v-cy)*sy+ty,height))
    if iteration>=2:
        # Cut the shoulder bridge inboard of the deltoid. Lower the axillary
        # rim independently of the breastplate and its horizontal panel lines.
        upper = np.clip((height-1.23)/.18,0,1)
        upper = upper*upper*(3-2*upper)
        taper=.26 if iteration>=4 else .15
        if iteration>=6:
            taper=(.30 if iteration>=8 else .27 if iteration>=7 else .38)*smoothstep((abs(q[:,0])-.030)/.13)
        q[:,0] *= 1-taper*upper
        q[:,2] -= .016*np.exp(-((height-1.252)/.055)**2)*(abs(q[:,0])/.18)**3
    return q


def smoothstep(x):
    t=np.clip(x,0,1)
    return t*t*(3-2*t)


def garment_weights(points,iteration):
    # Broad overlapping zones follow the rigid panels. At most two torso
    # bones meet at any one height alongside a small collar or strap influence.
    x,y,z=points.T
    if iteration>=3:
        t=smoothstep((z-.94)/.54)
        shoulder=.24*smoothstep((z-1.23)/.23)*smoothstep((abs(x)-.02)/.13)
        row=np.zeros((len(z),7))
        row[:,0]=.88*(1-t)
        row[:,2]=.10+.20*np.sin(np.pi*t)
        row[:,3]=1-row[:,0]-row[:,2]
        row*=1-shoulder[:,None]
        row[:,5]=shoulder*(x>0)
        row[:,6]=shoulder*(x<0)
        return row
    t=np.clip(np.interp(z,[1.00,1.10,1.20,1.32],[0,1,2,3]),0,3)
    row=np.zeros((len(z),7))
    for i in range(4):
        row[:,i]=np.maximum(1-abs(t-i),0)
    shoulder=.39*smoothstep((z-1.255)/.15)*smoothstep((abs(x)-.036)/.105)
    neck=.14*smoothstep((z-1.425)/.07)*(1-smoothstep((abs(x)-.03)/.08))
    row[:,:4]*=(1-shoulder-neck)[:,None]
    row[:,4]=neck
    row[:,5]=shoulder*(x>0)
    row[:,6]=shoulder*(x<0)
    return row


def body_tree(body):
    ev=body.evaluated_get(bpy.context.evaluated_depsgraph_get())
    mesh=ev.data
    m=np.asarray(ev.matrix_world)
    pos=coords(mesh)@m[:3,:3].T+m[:3,3]
    mesh.calc_loop_triangles()
    tri=np.empty(len(mesh.loop_triangles)*3,np.int32)
    mesh.loop_triangles.foreach_get('vertices',tri)
    return BVHTree.FromPolygons(pos.tolist(),tri.reshape(-1,3).tolist(),all_triangles=True)


def lattice_field(samples,vectors,points,step=.018):
    # Local averages extended over a smooth grid. This applies a common
    # correction to the inner and outer skins, straps and buckle relief.
    origin=np.minimum(points.min(0),samples.min(0))-3*step
    lim=np.maximum(points.max(0),samples.max(0))+3*step
    size=np.ceil((lim-origin)/step).astype(int)+1
    index=np.rint((samples-origin)/step).astype(int).T
    grid=np.zeros((*size,4))
    np.add.at(grid,tuple(index),np.column_stack((vectors,np.ones(len(samples)))))
    for axis in range(3):
        for _ in range(2):
            grid=(np.roll(grid,1,axis)+2*grid+np.roll(grid,-1,axis))*.25
    grid=grid[:,:,:,:3]/np.maximum(grid[:,:,:,3:],1e-9)
    coord=(points-origin)/step
    base=coord.astype(int)
    f=coord-base
    out=np.zeros_like(points)
    for off in np.ndindex(2,2,2):
        idx=tuple((base+off).T)
        out+=grid[idx]*np.where(off,f,1-f).prod(1)[:,None]
    return out


def clear_rest(body,points,iteration):
    bvh=body_tree(body)
    rng=np.random.default_rng(31415)
    ids=rng.choice(len(points),min(len(points),20000),replace=False)
    for _ in range(5):
        p=points[ids]
        move=np.zeros_like(p)
        for i,v in enumerate(p):
            q,n,_,d=bvh.find_nearest(v)
            normal=np.asarray(n)
            signed=(v-np.asarray(q))@normal
            tighten=max(0,signed-.014) if iteration>=5 else 0
            move[i]=(max(.005-signed,0)-min(.004,.28*tighten))*normal if iteration>=5 else max(.004-signed,0)*normal
        points+=lattice_field(p,move,points)
    return points


BONES = ('Hips','Spine','Spine1','Spine2','Neck','LeftShoulder','RightShoulder')


def panel_basis(points,iteration):
    x,_,z=points.T
    centers=np.array([.955,1.095,1.235,1.395,1.495])
    basis=np.exp(-.5*((z[:,None]-centers)/.075)**2)
    basis/=basis.sum(axis=1,keepdims=True)
    shoulder=smoothstep((z-1.225)/.175)*smoothstep((abs(x)-.022)/.119)
    if iteration>=5:
        front=smoothstep((-points[:,1]+.062)/.17)
        body=basis*(1-shoulder[:,None])
        if iteration>=9:
            side=smoothstep((abs(x)-.083)/.074)*np.exp(-((z-1.175)/.098)**2)
            return np.column_stack((body*(1-side[:,None]),(1-shoulder)*side,shoulder*front,shoulder*(1-front)))
        return np.column_stack((body,shoulder*front,shoulder*(1-front)))
    return np.column_stack((basis*(1-shoulder[:,None]),shoulder))


def calibrate_weights(armor,body,rig,q,iteration):
    """Fit six broad leather zones to baked skin motion with a penalty on edge strain."""
    scene=bpy.context.scene
    ad=rig.animation_data
    original=ad.action,ad.action_slot,scene.frame_current,scene.frame_subframe
    bones=[rig.pose.bones['mixamorig:'+n] for n in ('Hips','Spine1','Spine2','LeftShoulder','RightShoulder')]
    rng=np.random.default_rng(442)
    ids=rng.choice(len(q),4500,replace=False)
    p=q[ids]
    rest_body=coords(body.data)
    world=np.asarray(body.matrix_world)
    rest_body=rest_body@world[:3,:3].T+world[:3,3]
    bvh=body_tree(body)
    body.data.calc_loop_triangles()
    tri=np.array([tuple(t.vertices) for t in body.data.loop_triangles])
    bn=np.zeros((len(body.data.vertices),len(rig.data.bones)))
    bone_ids={b.name:i for i,b in enumerate(rig.data.bones)}
    for v in body.data.vertices:
        for g in v.groups:
            n=body.vertex_groups[g.group].name
            if n in bone_ids: bn[v.index,bone_ids[n]]=g.weight
    skin=[]
    for v in p:
        loc,_,face,_=bvh.find_nearest(v)
        ix=tri[face]
        a,b,c=rest_body[ix]
        st=np.linalg.lstsq(np.column_stack((b-a,c-a)),np.asarray(loc)-a,rcond=None)[0]
        bary=np.clip([1-st.sum(),*st],0,1)
        skin.append((bary/bary.sum())@bn[ix])
    skin=np.array(skin)
    edges=np.array([tuple(e.vertices) for e in armor.data.edges])
    length=np.linalg.norm(q[edges[:,0]]-q[edges[:,1]],axis=1)
    ix=np.flatnonzero((length>.0015)&(length<.025))
    ix=rng.choice(ix,min(4500,len(ix)),replace=False)
    e=edges[ix]
    L=length[ix]
    samples=np.vstack((p,q[e[:,0]],q[e[:,1]]))
    basis=panel_basis(samples,iteration)
    # Each zone has a convex palette. Only the strap zone can use its clavicle.
    zone,bone=np.nonzero(np.array([[1,1,1,0]]*(6 if iteration>=9 else 5)+[[1,1,1,1]]*(2 if iteration>=5 else 1)))
    prior=np.array([[.90,.08,.02,0],[.58,.30,.12,0],[.16,.40,.44,0],
                    [.02,.15,.83,0],[0,.08,.92,0],[0,.16,.32,.52]])
    if iteration>=5:
        prior=np.vstack((prior,prior[-1]))
    if iteration>=9:
        prior=np.insert(prior,5,[.34,.34,.32,0],axis=0)
    coefficients=prior[zone,bone].copy()
    def design(m):
        xyz=np.einsum('bij,nj->nib',m[:,:,:3],samples)+m[:,:,3].T
        lateral=np.where((samples[:,0]>0)[:,None],xyz[:,:,3],xyz[:,:,4])
        columns=np.concatenate((xyz[:,:,:3],lateral[:,:,None]),axis=2)
        # Subtract a common transform. Zone coefficients sum to one.
        return basis[:,None,zone]*(columns[:,:,bone]-xyz[:,:,:1]),xyz[:,:,0]
    fits=[]
    h=np.eye(len(zone))*.001
    g=coefficients*.001
    rig.data.pose_position='POSE'
    for clip,count in [('idle',2),('walking',4),('running',6)]:
        ad.action=bpy.data.actions[clip]
        ad.action_slot=ad.action.slots[0]
        for frame in np.unique(np.rint(np.linspace(*ad.action.frame_range,count)).astype(int)):
            scene.frame_set(int(frame))
            matrices={b.name:np.asarray(rig.matrix_world@b.matrix@b.bone.matrix_local.inverted()@rig.matrix_world.inverted())[:3] for b in rig.pose.bones}
            m=np.array([matrices[b.name] for b in rig.data.bones])
            target=np.einsum('nb,bij,nj->ni',skin,m[:,:,:3],p)+skin@m[:,:,3]
            A,origin=design(np.array([matrices[b.name] for b in bones]))
            a=A[:len(p)].reshape(-1,len(zone))
            y=(target-origin[:len(p)]).ravel()
            h+=a.T@a/len(p)
            g+=a.T@y/len(p)
            de=(A[len(p):len(p)+len(e)]-A[len(p)+len(e):])/L[:,None,None]
            do=(origin[len(p):len(p)+len(e)]-origin[len(p)+len(e):])/L[:,None]
            fits.append((de,do))
    ad.action,ad.action_slot=original[:2]
    scene.frame_set(original[2],subframe=original[3])
    rig.data.pose_position='REST'
    bpy.context.view_layer.update()
    # Linearize edge lengths twice. The solve is only 19 variables.
    for _ in range(2):
        H=h.copy(); G=g.copy()
        for de,do in fits:
            vec=do+de@coefficients
            direction=vec/np.maximum(np.linalg.norm(vec,axis=1),1e-8)[:,None]
            a=np.einsum('ni,nij->nj',direction,de)
            y=1-np.einsum('ni,ni->n',direction,do)
            penalty=(.40 if iteration>=8 else .32 if iteration>=6 else .46 if iteration>=5 else .16)**2/len(e)
            H+=penalty*(a.T@a)
            G+=penalty*(a.T@y)
        rate=1/np.linalg.eigvalsh(H)[-1]
        previous=coefficients.copy()
        for k in range(120):
            proposed=coefficients+(k/(k+3))*(coefficients-previous)
            previous=coefficients.copy()
            proposed-=rate*(H@proposed-G)
            for j in range(len(prior)):
                ix=zone==j
                values=proposed[ix]
                ordered=np.sort(values)[::-1]
                shift=(np.cumsum(ordered)-1)/np.arange(1,len(ordered)+1)
                coefficients[ix]=np.maximum(values-shift[np.nonzero(ordered>shift)[0][-1]],0)
    palette=np.zeros_like(prior)
    palette[zone,bone]=coefficients
    print("Calibrated palette",palette.tolist(),flush=True)
    w=panel_basis(q,iteration)@palette
    result=np.zeros((len(q),len(BONES)))
    result[:,[0,2,3]]=w[:,:3]
    result[:,5]=w[:,3]*(q[:,0]>0)
    result[:,6]=w[:,3]*(q[:,0]<=0)
    if iteration>=7:
        # The short shoulder bridge follows the clavicle above the armhole.
        # The broad leather panels retain their strain-regularized weights.
        ramp=smoothstep((q[:,2]-1.29)/.15)*smoothstep((abs(q[:,0])-.024)/.105)
        clav=(.06 if iteration>=9 else .12 if iteration>=8 else .48)*ramp
        result*=1-clav[:,None]
        result[:,5]+=clav*(q[:,0]>0)
        result[:,6]+=clav*(q[:,0]<=0)
    return result


def resolve_poses(body,rig,points,weights,iteration):
    # Query the actual animated character, then pull contact-plane corrections
    # back through the four-influence skin binding. Only the rest mesh changes.
    scene=bpy.context.scene
    ad=rig.animation_data
    initial=(ad.action,ad.action_slot,scene.frame_current,scene.frame_subframe,rig.data.pose_position)
    rng=np.random.default_rng(973)
    ids=rng.choice(len(points),min(len(points),10500),replace=False)
    W=weights[ids]
    source=points.copy()
    body.data.calc_loop_triangles()
    tri=np.array([tuple(t.vertices) for t in body.data.loop_triangles])
    arm_groups={g.index for g in body.vertex_groups if g.name.endswith('Arm') or 'Hand' in g.name}
    arm_weight=np.array([sum(g.weight for g in v.groups if g.group in arm_groups) for v in body.data.vertices])
    limb=arm_weight[tri].mean(1)>.48
    poses=[(body_tree(body),np.tile(np.eye(4)[:3],(len(ids),1,1)))]
    rig.data.pose_position='POSE'
    for clip,count in [('idle',5),('walking',11),('running',15)] if iteration>=6 else [('idle',3),('walking',7),('running',9)]:
        ad.action=bpy.data.actions[clip]
        ad.action_slot=ad.action.slots[0]
        for frame in np.unique(np.rint(np.linspace(*ad.action.frame_range,count)).astype(int)):
            scene.frame_set(int(frame))
            matrices=[]
            for name in BONES:
                b=rig.pose.bones['mixamorig:'+name]
                matrices.append(np.asarray(rig.matrix_world@b.matrix@b.bone.matrix_local.inverted()@rig.matrix_world.inverted())[:3])
            poses.append((body_tree(body),np.einsum('ij,jkl->ikl',W,np.array(matrices))))
    ad.action,ad.action_slot=initial[:2]
    rig.data.pose_position=initial[4]
    scene.frame_set(initial[2],subframe=initial[3])
    bpy.context.view_layer.update()
    for step in range(14 if iteration>=9 else 10 if iteration>=6 else 8 if iteration>=4 else 6):
        rest=points[ids]
        deepest=np.zeros(len(ids))
        moves=np.zeros_like(rest)
        for bvh,m in poses:
            posed=np.einsum('ijk,ik->ij',m[:,:,:3],rest)+m[:,:,3]
            normal=np.empty_like(posed)
            signed=np.empty(len(ids))
            region=np.empty(len(ids),bool)
            for i,v in enumerate(posed):
                q,n,ti,dist=bvh.find_nearest(v)
                region[i]=limb[ti]
                normal[i]=n
                signed[i]=dist if (v-np.asarray(q))@normal[i]>=0 else -dist
            need=.003-signed
            if iteration>=6:
                # A swinging arm can touch the OUTSIDE of the side belts. Its
                # inward-facing surface must not drive the belt through ribs.
                grad=np.einsum('ijk,ij->ik',m[:,:,:3],normal)
                radial=rest[:,:2]-[0,-.035]
                inward=(grad[:,:2]*radial).sum(1)<0
                contact_priority=.32 if iteration>=8 else .08
                if iteration>=9:
                    contact_priority=.30 if step<7 else .05
                need[region & inward & (rest[:,2]<1.37)] *= contact_priority
            active=need>deepest
            grad=np.einsum('ijk,ij->ik',m[active,:,:3],normal[active])
            moves[active]=(need[active]/np.maximum((grad*grad).sum(axis=1),1e-8))[:,None]*grad
            deepest[active]=need[active]
        offset=points-source+.80*lattice_field(rest,moves,points,.015 if iteration>=9 and step>=7 else .020)
        if iteration>=7:
            # Prefer a smooth, seated rim to chasing isolated shoulder-skin tips.
            strap=smoothstep((source[:,2]-1.365)/.075)*smoothstep((abs(source[:,0])-.045)/.065)
            cap=.043-(.016 if iteration>=8 else .025)*strap
            offset*=np.minimum(1,cap/np.maximum(np.linalg.norm(offset,axis=1),1e-10))[:,None]
        norm=np.linalg.norm(offset,axis=1)
        points[:]=source+offset*np.minimum(1,(.043 if iteration>=6 else .028 if iteration>=4 else .035)/np.maximum(norm,1e-10))[:,None]
    if iteration>=6:
        points=finish_clearance(body,points)
    return points


def finish_clearance(body,points):
    # Keep the unmasked T-pose valid after the animated envelope updates.
    bvh=body_tree(body)
    rng=np.random.default_rng(551)
    ids=rng.choice(len(points),min(18000,len(points)),replace=False)
    for _ in range(3):
        p=points[ids]
        moves=np.zeros_like(p)
        for i,v in enumerate(p):
            q,n,_,d=bvh.find_nearest(v)
            delta=.002-(v-np.asarray(q))@np.asarray(n)
            if delta>0:
                moves[i]=np.asarray(n)*delta
        points+=lattice_field(p,moves,points,.013)
    return points


def polish_contacts(armor,body,rig,q,weights):
    """Seat the shoulder tips, then resolve exact crossing faces with small smooth patches."""
    scene=bpy.context.scene
    ad=rig.animation_data
    original=ad.action,ad.action_slot,scene.frame_current,scene.frame_subframe
    shoulder=smoothstep((abs(q[:,0])-.055)/.08)*smoothstep((q[:,2]-1.399)/.055)
    q[:,2]-=.008*shoulder
    armor.data.calc_loop_triangles()
    faces=np.array([tuple(t.vertices) for t in armor.data.loop_triangles],dtype=np.int32)
    faces_list=faces.tolist()
    body.data.calc_loop_triangles()
    tri=np.array([tuple(t.vertices) for t in body.data.loop_triangles])
    arm_ids={g.index for g in body.vertex_groups if g.name.endswith('Arm') or 'Hand' in g.name}
    arm=np.array([sum(g.weight for g in v.groups if g.group in arm_ids) for v in body.data.vertices])
    limb=arm[tri].mean(1)>.45
    pose_data=[]
    rig.data.pose_position='POSE'
    for clip,frames in [('idle',[1,46,85]),('walking',[1,6,10,16,21,26,31]),
                        ('running',[1,3,5,7,9,11,13,15,17,19])]:
        ad.action=bpy.data.actions[clip]
        ad.action_slot=ad.action.slots[0]
        for frame in frames:
            scene.frame_set(frame)
            matrices=[]
            for name in BONES:
                b=rig.pose.bones['mixamorig:'+name]
                matrices.append(np.asarray(rig.matrix_world@b.matrix@b.bone.matrix_local.inverted()@rig.matrix_world.inverted())[:3])
            pose_data.append((body_tree(body),np.einsum('ij,jkl->ikl',weights,np.array(matrices))))
    ad.action,ad.action_slot=original[:2]
    scene.frame_set(original[2],subframe=original[3])
    rig.data.pose_position='REST'
    bpy.context.view_layer.update()
    static=[(body_tree(body),None)]
    for poses in [pose_data+static]*3+[static]*6:
        depth=np.zeros(len(q))
        move=np.zeros_like(q)
        for bvh,m in poses:
            p=q if m is None else np.einsum('ijk,ik->ij',m[:,:,:3],q)+m[:,:,3]
            garment=BVHTree.FromPolygons(p.tolist(),faces_list,all_triangles=True)
            crossing=garment.overlap(bvh)
            if not crossing:
                continue
            idx=np.array(crossing)
            if m is not None:
                idx=idx[~limb[idx[:,1]]]
            for k in np.unique(faces[idx[:,0]]):
                loc,n,nearest,_=bvh.find_nearest(p[k])
                if m is not None and limb[nearest]:
                    continue
                n=np.asarray(n)
                gap=(p[k]-np.asarray(loc))@n
                need=.0025-gap
                if need<=depth[k]:
                    continue
                grad=n if m is None else n@m[k,:,:3]
                depth[k]=need
                move[k]=grad*(need/(grad@grad))
        if not depth.any():
            continue
        # A crossing face can be much smaller than a lattice cell. Use a
        # Gaussian patch around the deepest sample and suppress duplicate peaks.
        local=q.copy()
        for _ in range(45):
            k=np.argmax(depth)
            if depth[k]<=0:
                break
            dd=np.sum((local-local[k])**2,axis=1)
            q+=np.exp(-dd/(2*.012**2))[:,None]*np.clip(move[k],-.006,.006)
            depth[dd<.020**2]=0
    return q


def bind(armor, body, rig, points, iteration, weights):
    """Smooth the body's torso weights in rest space. Collapse arm chains to clavicles."""
    names=['Hips','Spine','Spine1','Spine2','Neck','LeftShoulder','RightShoulder']
    bone={b.name.rsplit(':',1)[-1]:b.name for b in rig.data.bones}
    groups=[armor.vertex_groups.new(name=bone[n]) for n in names]
    if iteration>=2:
        row=weights
    else:
        col={name:i for i,name in enumerate(names)}
        remap={}
        for g in body.vertex_groups:
            name=g.name.rsplit(':',1)[-1]
            if name not in col:
                if name.startswith(('Right','Left')):
                    side='Right' if name.startswith('Right') else 'Left'
                    name='Hips' if 'Leg' in name or 'Foot' in name or 'Toe' in name else side+'Shoulder'
                else:
                    name='Neck'
            remap[g.index]=col[name]
        b=coords(body.data)
        m=np.asarray(body.matrix_world)
        b=b@m[:3,:3].T+m[:3,3]
        rows=np.zeros((len(b),len(names)))
        for v in body.data.vertices:
            for g in v.groups:
                if g.group in remap:
                    rows[v.index,remap[g.group]]+=g.weight
        ids=np.flatnonzero((abs(b[:,0])<.25)&(b[:,2]>.82)&(b[:,2]<1.56))
        tree=KDTree(len(ids))
        for i in ids:
            tree.insert(b[i],int(i))
        tree.balance()
        # Cache a smooth field on a lattice. Evaluate the same field on both sides
        # of the leather and across disconnected UV islands.
        step=.022
        origin=points.min(0)-step
        indices=(points-origin)/step
        size=np.ceil(indices.max(0)).astype(int)+2
        lattice=np.empty((*size,len(names)))
        for index in np.ndindex(*size):
            p=origin+np.asarray(index)*step
            near=tree.find_n(p,22)
            ix=[i for _,i,d in near]
            d2=np.array([d*d for _,i,d in near])
            w=np.exp(-(d2-d2.min())/(2*.029**2))
            lattice[index]=w@rows[ix]/w.sum()
        row=np.zeros((len(points),len(names)))
        ix=indices.astype(int)
        f=indices-ix
        for off in np.ndindex(2,2,2):
            j=(ix+off).T
            w=np.where(off,f,1-f).prod(axis=1)
            row+=w[:,None]*lattice[j[0],j[1],j[2]]
    ix=np.argsort(row,axis=1)[:,-4:]
    values=np.take_along_axis(row,ix,axis=1)
    values/=values.sum(axis=1,keepdims=True)
    for i,(js,ws) in enumerate(zip(ix,values)):
        for j,w in zip(js,ws):
            if w>0:
                groups[j].add([i],float(w),'REPLACE')
    armor.parent=rig
    armor.matrix_parent_inverse=rig.matrix_world.inverted()
    armor.matrix_world=Matrix.Identity(4)
    mod=armor.modifiers.new('Cuirass · permanent skeleton','ARMATURE')
    mod.object=rig


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--iteration',type=int,choices=range(1,11),default=10)
    parser.add_argument('--output',type=Path,default=ROOT/'generated/hybrid_male_armored_v3.blend')
    args=parser.parse_args(sys.argv[sys.argv.index('--')+1:] if '--' in sys.argv else [])
    out=args.output.resolve()
    if out.exists() or out.suffix!='.blend':
        raise ValueError('Specify an unused .blend output path.')
    src=ROOT/'generated/leather_armor_37d9d3ab.glb'
    if Path(bpy.data.filepath).resolve()!=ROOT/'generated/hybrid_male.blend':
        raise ValueError('Start from generated/hybrid_male.blend.')
    body=bpy.context.scene.objects['Human']
    rig=bpy.context.scene.objects['Human.rig']
    if len(rig.data.bones)!=52 or len(body.data.vertices)!=13380:
        raise ValueError('Unexpected canonical character.')
    pose=rig.data.pose_position
    rig.data.pose_position='REST'
    bpy.context.view_layer.update()
    armor=prepare_mesh(src)
    p=coords(armor.data)
    base=6 if args.iteration==10 else args.iteration
    q=fit(p,base)
    if base>=2:
        q=clear_rest(body,q,base)
    weights=calibrate_weights(armor,body,rig,q,base) if base>=4 else garment_weights(q,base)
    if base>=3:
        q=resolve_poses(body,rig,q,weights,base)
    if args.iteration==10:
        q=polish_contacts(armor,body,rig,q,weights)
    armor.data.vertices.foreach_set('co',q.astype(np.float32).ravel())
    armor.data.update()
    bind(armor,body,rig,q,args.iteration,weights)
    bpy.context.view_layer.update()
    ev=armor.evaluated_get(bpy.context.evaluated_depsgraph_get())
    error=np.linalg.norm(coords(ev.data)-q,axis=1).max()
    if error>1e-5 or not np.isfinite(q).all():
        raise RuntimeError(f'Rest binding mismatch {error}')
    rig.data.pose_position=pose
    bpy.context.view_layer.update()
    bpy.ops.object.select_all(action='DESELECT')
    armor.select_set(True)
    bpy.context.view_layer.objects.active=armor
    out.parent.mkdir(exist_ok=True,parents=True)
    bpy.ops.file.pack_all()
    bpy.ops.wm.save_as_mainfile(filepath=str(out),relative_remap=False)
    print('Fit saved',out,'rest error',error,flush=True)


if __name__=='__main__':
    main()
