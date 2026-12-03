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
    start=p.copy()
    for _ in range(5 if articulated else 3):
        correction=np.zeros_like(p);severity=np.zeros(len(p))
        for skin,M,t in cases:
            moving=np.einsum('nij,nj->ni',M,p)+t
            d,n=distances(skin,moving)
            push=np.maximum((.65 if articulated else .30)*clearance-d,0)
            stronger=push>severity
            if stronger.any():
                # For a contact inequality, the rest-space normal is M transpose times n.
                gradient=np.einsum('ni,nij->nj',n[stronger],M[stronger])
                lengths=(gradient*gradient).sum(1).clip(.12)
                correction[stronger]=gradient*(push[stronger]/lengths)[:,None]
                severity[stronger]=push[stronger]
        field=lattice_field(p,correction,p,step=np.ptp(start[:,2])*.02)
        if articulated:
            # Direct feedback preserves thin concave sleeve clearances that cancel
            # when opposite corrections share an armpit lattice cell.
            p=p+.43*field+.31*graph_field(p,faces,correction)+.30*correction
        else:
            p=p+.78*field+.15*graph_field(p,faces,correction)
        d,n=distances(rest,p)
        p+=.85*lattice_field(p,np.maximum(clearance*.40-d,0)[:,None]*n,p,step=.015)
        delta=p-start;p=start+delta*np.minimum(1,.035/np.maximum(np.linalg.norm(delta,axis=1),1e-9))[:,None]
    return p
