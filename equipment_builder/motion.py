"""Deterministic clip-specific contact projections pulled back through linear skinning."""
import bpy
import numpy as np
from .common import opt,triangles,tree,distances,graph_field
from experiments.armor_fit.fit_armor_v3 import lattice_field


def correct(p,faces,body,rig,names,weights,clearance,articulated=False):
    scene=bpy.context.scene
    world=np.asarray(rig.matrix_world)
    inv=np.linalg.inv(world)
    body_faces=triangles(body)
    lo,hi=opt.clip_range(rig)
    cases=[]
    rest=tree(opt.world_vertices(body),body_faces)
    rig.data.pose_position='POSE'
    for frame in np.unique(np.rint(np.linspace(lo,hi,12)).astype(int)):
        scene.frame_set(int(frame))
        bones=np.stack([np.asarray(rig.matrix_world@rig.pose.bones[name].matrix@
                             rig.data.bones[name].matrix_local.inverted())@inv for name in names])
        transform=(weights@bones.reshape(len(names),16)).reshape(-1,4,4)
        cases.append((tree(opt.world_vertices(body),body_faces),transform[:,:3,:3],transform[:,:3,3]))
    rig.data.pose_position='REST';bpy.context.view_layer.update()
    if articulated:
        return solve_articulated(p, faces, rest, cases, clearance)
    start=p.copy()
    for _ in range(3):
        correction=np.zeros_like(p);severity=np.zeros(len(p))
        for skin,M,t in cases:
            moving=np.einsum('nij,nj->ni',M,p)+t
            d,n=distances(skin,moving)
            push=np.maximum(.30*clearance-d,0)
            stronger=push>severity
            if stronger.any():
                # For a contact inequality, the rest-space normal is M transpose times n.
                gradient=np.einsum('ni,nij->nj',n[stronger],M[stronger])
                lengths=(gradient*gradient).sum(1).clip(.12)
                correction[stronger]=gradient*(push[stronger]/lengths)[:,None]
                severity[stronger]=push[stronger]
        field=lattice_field(p,correction,p,step=np.ptp(start[:,2])*.02)
        p=p+.78*field+.15*graph_field(p,faces,correction)
        d,n=distances(rest,p)
        p+=.85*lattice_field(p,np.maximum(clearance*.40-d,0)[:,None]*n,p,step=.015)
        delta=p-start;p=start+delta*np.minimum(1,.035/np.maximum(np.linalg.norm(delta,axis=1),1e-9))[:,None]
    return p

def solve_articulated(points, faces, rest, poses, clearance):
    """Project simultaneous rest/walk contact inequalities into rest space."""
    p=points.copy()
    height=np.ptp(p[:,2])
    rest_matrix=np.broadcast_to(np.eye(3),(len(p),3,3))
    cases=[*poses,(rest,rest_matrix,np.zeros((1,3)))]
    for _ in range(6):
        constraints=[]
        for skin,M,t in cases:
            v=np.einsum('nij,nj->ni',M,p)+t
            d,n=distances(skin,v)
            margin=.65*clearance
            need=margin-d
            # A broad triangle can cross skin even with its vertices outside.
            # Give each corner the strongest nearby centre constraint as well.
            near=faces[(d[faces].min(1)<margin+.018)]
            if len(near):
                dc,nc=distances(skin,v[near].mean(1))
                ids=np.flatnonzero(dc<margin)
                if len(ids):
                    ordered=ids[np.argsort(dc[ids],kind='stable')]
                    corner_ids=near[ordered].ravel()
                    chosen,first=np.unique(corner_ids,return_index=True)
                    fc=ordered[first//3]
                    mask=margin-dc[fc]>need[chosen]
                    chosen,fc=chosen[mask],fc[mask]
                    need[chosen]=margin-dc[fc]
                    n[chosen]=nc[fc]
            g=np.einsum('ni,nij->nj',n,M)
            idx=np.flatnonzero(need>-.014)
            constraints.append((idx,g[idx],need[idx],np.maximum((g[idx]**2).sum(1),.15)))
        step=np.zeros_like(p)
        for _ in range(4):
            for idx,g,need,den in constraints:
                gap=need-np.einsum('ij,ij->i',g,step[idx])
                step[idx]+=g*(np.maximum(gap,0)/den)[:,None]
        smooth_step=graph_field(p,faces,step,steps=2)
        field=lattice_field(p,step,p,step=height*.024)
        p+=.62*step+.23*smooth_step+.12*field
        delta=p-points
        p=points+delta*np.minimum(1,.09*height/np.maximum(np.linalg.norm(delta,axis=1),1e-9))[:,None]
    return p
