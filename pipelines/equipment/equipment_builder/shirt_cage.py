"""Fit a detailed shirt through a connected, four-opening anatomical control mesh."""
import bpy
import numpy as np
from .common import opt, tree, triangles, skin_weights, distances
from .torso import sample, smooth
from .legs import mesh_edges


def control_mesh(rule):
    segments = 24
    ang = 2*np.pi*np.arange(segments)/segments
    radius = np.mean([arm[5][0,3] for arm in rule.sleeves])
    hem, _, neck = rule.dz
    # Four transverse rows bound the armhole, followed by the collar.
    z = np.r_[np.linspace(hem, -radius, 7), np.linspace(-radius, .70*radius, 5)[1:], neck]
    torso = sample(rule.z, rule.dst, np.interp(z, rule.dz, rule.sz))
    points, faces = [], []
    for row, (height, (cx, cy, rx, ry)) in enumerate(zip(z,torso)):
        if row == len(z)-1:
            cx,cy,rx,ry=rule.neck
            rx+=rule.clearance; ry+=rule.clearance
        points.extend(np.column_stack((cx+rx*np.cos(ang),cy+ry*np.sin(ang),np.full(segments,height))))
    def vertex(row,k):
        return row*segments+k%segments
    def quad(a,b,c,d):
        faces.extend(((a,b,c),(a,c,d)))
    for row in range(len(z)-1):
        for k in range(segments):
            if 6<=row<10 and (k+3)%(segments//2)<6:
                continue
            quad(vertex(row,k),vertex(row,k+1),vertex(row+1,k+1),vertex(row+1,k))
    for arm,side in zip(rule.sleeves,('Right','Left')):
        sign,_,_,u,_,dst,root,cuff=arm
        mid=segments//2 if sign<0 else 0
        left,right=mid-3,mid+3
        loop=([vertex(6,k) for k in range(left,right)]+[vertex(j,right) for j in range(6,10)]
              +[vertex(10,k) for k in range(right,left,-1)]+[vertex(j,left) for j in range(10,6,-1)])
        yz=np.asarray(points)[loop,1:]
        center=(yz.min(0)+yz.max(0))/2
        offsets=(yz-center)/np.maximum(np.ptp(yz,axis=0)*.5,1e-8)
        theta=np.arctan2(offsets[:,1],offsets[:,0])
        elbow=(rule.joints[side+'ForeArm'][0]-root)/(cuff-root)
        # Extra rings on both sides of the elbow provide a continuous weight transition.
        levels=np.unique(np.round(np.r_[np.linspace(.13,1,10),
                                        np.clip(elbow+np.array([-.085,0,.085]),.13,1)],3))
        for t in levels:
            cy,cz,ry,rz=sample(.972*u,dst,[t])[0]
            ring=np.column_stack([np.full(len(loop),root+t*(cuff-root)),
                                  cy+ry*np.cos(theta),cz+rz*np.sin(theta)])
            start=len(points);points.extend(ring)
            next_loop=list(range(start,start+len(loop)))
            for k,a in enumerate(loop):
                j=(k+1)%len(loop)
                quad(a,loop[j],next_loop[j],next_loop[k])
            loop=next_loop
    faces=np.asarray(faces)
    used,inverse=np.unique(faces,return_inverse=True)
    return rule.world(np.asarray(points)[used]),inverse.reshape(faces.shape)


def frames(t):
    edge=t[:,1]-t[:,0]
    normal=np.cross(edge,t[:,2]-t[:,0])
    def unit(v):
        return v/np.maximum(np.linalg.norm(v,axis=1)[:,None],1e-12)
    edge,normal=unit(edge),unit(normal)
    return np.stack((edge,np.cross(normal,edge),normal),axis=1)


class Binding:
    def __init__(self, detail, cage, faces):
        bvh=tree(cage,faces)
        nearest=[bvh.find_nearest(p) for p in detail]
        foot=np.array([x[0] for x in nearest])
        self.index=faces[[x[2] for x in nearest]]
        t=cage[self.index]
        a,b=t[:,1]-t[:,0],t[:,2]-t[:,0]
        cross=np.cross(a,b)
        mag=np.maximum((cross*cross).sum(1),1e-16)
        v=(np.cross(foot-t[:,0],b)*cross).sum(1)/mag
        w=(np.cross(a,foot-t[:,0])*cross).sum(1)/mag
        weights=np.clip(np.column_stack((1-v-w,v,w)),0,1)
        self.bary=weights/weights.sum(1)[:,None]
        foot=(t*self.bary[:,:,None]).sum(1)
        self.offset=np.einsum('nij,nj->ni',frames(t),detail-foot)

    def surface(self,cage):
        t=cage[self.index]
        return (t*self.bary[:,:,None]).sum(1)+np.einsum('ni,nij->nj',self.offset,frames(t))

    def interpolate(self,values):
        return (values[self.index]*self.bary[:,:,None]).sum(1)


def normalize(weights):
    drop=np.argsort(weights,axis=1)[:,:-4]
    np.put_along_axis(weights,drop,0.,axis=1)
    return weights/weights.sum(1)[:,None]


def fit(rule,raw,body,rig,trousers,names,folder):
    detail=rule.map(raw)
    cage,faces=control_mesh(rule)
    binding=Binding(detail,cage,faces)
    original=cage.copy()
    _,keep=rule.skin_rule(cage)
    # The collar's nearest donor can be entirely head-weighted on this rig.
    # Carry that contribution on the neck so the shirt follows neck movement.
    donor_names=[*names,rule.names['Head']]
    donors=skin_weights(body,cage,donor_names,keep)
    weights=donors[:,:-1].copy()
    weights[:,names.index(rule.names['Neck'])]+=donors[:,-1]
    weights=rule.soften_skin(cage,cage,names,weights)
    if trousers:
        top=opt.world_vertices(trousers)[:,2].max()
        hem=smooth((top+.06*rule.height-cage[:,2])/(.12*rule.height))
        ix=hem>0
        if ix.any():
            w=skin_weights(trousers,cage[ix],names,lambda x:x)
            weights[ix]+=(w-weights[ix])*hem[ix,None]
    edges=mesh_edges(faces)
    a,b=np.concatenate((edges,edges[:,::-1])).T
    degree=np.bincount(a,minlength=len(cage))[:,None]
    def diffuse(field,amount):
        sums=np.zeros_like(field);np.add.at(sums,a,field[b])
        return (1-amount)*field+amount*sums/degree
    for _ in range(2): weights=diffuse(weights,.23)
    weights=normalize(binding.interpolate(weights))

    rest_body=opt.world_vertices(body)
    bf=triangles(body)
    rest=tree(rest_body,bf)
    scene=bpy.context.scene
    lo,hi=opt.clip_range(rig)
    inv=np.linalg.inv(np.asarray(rig.matrix_world))
    poses=[]
    rig.data.pose_position='POSE'
    for frame in np.unique(np.rint(np.linspace(lo,hi,8)).astype(int)):
        scene.frame_set(int(frame))
        bones=np.stack([np.asarray(rig.matrix_world@rig.pose.bones[n].matrix@
                          rig.data.bones[n].matrix_local.inverted())@inv for n in names])
        transforms=(weights@bones.reshape(len(names),16)).reshape(-1,4,4)
        poses.append((tree(opt.world_vertices(body),bf),transforms[:,:3,:3],transforms[:,:3,3]))
    rig.data.pose_position='REST';bpy.context.view_layer.update()
    # Regularize only control displacement. The source folds and the signed local
    # detail coordinates remain independent on either side.
    from mathutils.kdtree import KDTree
    local=rule.local(original)
    lookup=KDTree(len(local))
    for i,point in enumerate(local):lookup.insert(point,i)
    lookup.balance()
    mirrored=local.copy();mirrored[:,0]*=-1
    pairs=[lookup.find(p) for p in mirrored]
    opposite=np.array([p[1] for p in pairs])
    symmetry=.20*np.exp(-(np.array([p[2] for p in pairs])/(.08*rule.height))**2)
    for it in range(10):
        q=binding.surface(cage)
        sd,n=distances(rest,q)
        need=np.maximum(1.25*rule.clearance-sd,0)
        offset=n*need[:,None]
        if trousers:
            layer=rule.over_trousers(q,trousers)-q
            offset+=layer
        if it>=3:
            for skin,M,t in poses:
                v=np.einsum('nij,nj->ni',M,q)+t
                d,n=distances(skin,v)
                push=.65*rule.clearance-d
                stronger=push>np.maximum(need,0)
                if stronger.any():
                    g=np.einsum('ni,nij->nj',n[stronger],M[stronger])
                    offset[stronger]=g*(push[stronger]/np.maximum((g*g).sum(1),.25))[:,None]
                    need[stronger]=push[stronger]
        # Accumulate through the attachment, then regularize on the sewn control
        # surface. Opposite sides of the armpit remain independent in this graph.
        active=np.linalg.norm(offset,axis=1)>1e-5
        sums=np.zeros_like(cage);total=np.zeros(len(cage))
        for k in range(3):
            ids=binding.index[:,k];factor=binding.bary[:,k]
            np.add.at(sums,ids,offset*factor[:,None])
            np.add.at(total,ids,factor*np.where(active,1.,.10))
        step=sums/np.maximum(total[:,None],1)
        step=diffuse(step,.35)
        delta=diffuse(cage-original+.78*step,.18)
        reflected=delta[opposite]@rule.axes.T
        reflected[:,0]*=-1
        delta+=(reflected@rule.axes-delta)*symmetry[:,None]
        limit=.09*rule.height
        cage=original+delta*np.minimum(1,limit/np.maximum(np.linalg.norm(delta,axis=1),1e-9))[:,None]
    q=binding.surface(cage)
    np.savez_compressed(folder/'control_surface.npz',rest=original,fitted=cage,faces=faces,
                        triangle_vertices=binding.index,barycentric=binding.bary,local_offsets=binding.offset)
    return q,weights,dict(vertices=len(cage),triangles=len(faces),fit_frames=8,
                          max_control_displacement_mm=float(np.linalg.norm(cage-original,axis=1).max()*1000),
                          identity_error_m=float(np.linalg.norm(binding.surface(original)-detail,axis=1).max()))
