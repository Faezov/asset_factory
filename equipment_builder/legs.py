"""Trouser landmarks, tubular anatomy and a three-opening procedural alternative."""
import math
import numpy as np
import bpy
from .common import unit, opt, triangles, tree


def sections(p,edges,levels):
    """Exact mesh/plane edge intersections, independent of tessellation and vertex IDs."""
    a,b=p[edges[:,0]],p[edges[:,1]]
    lo=np.minimum(a[:,2],b[:,2]);hi=np.maximum(a[:,2],b[:,2])
    rings=[]
    for z in levels:
        sel=(lo<=z)&(hi>z)
        start,end=a[sel],b[sel]
        f=(z-start[:,2])/(end[:,2]-start[:,2])
        rings.append(start[:,:2]+f[:,None]*(end[:,:2]-start[:,:2]))
    return rings


def mesh_edges(f):
    return np.unique(np.sort(np.concatenate([f[:,[0,1]],f[:,[1,2]],f[:,[2,0]]]),axis=1),axis=0)


def gap(r):
    if len(r)<6:return 0.
    x=np.sort(r[:,0])
    a=x[x<0];b=x[x>=0]
    if min(len(a),len(b))<2:return 0.
    return (b[0]-a[-1])/max(np.ptp(x),1e-8)


def crotch(rings,levels):
    separated=np.array([gap(r)>.018 for r in rings])
    middle=np.flatnonzero(separated & (levels>.22)&(levels<.93))
    if not len(middle): raise ValueError('Could not identify two legs and a crotch in the source orientation')
    for i in range(middle[0]+1,len(levels)-2):
        if not np.any(separated[i:i+3]):return float(.5*(levels[i-1]+levels[i]))
    return float(levels[middle[-1]])


def profile(rings):
    table=[]
    for r in rings:
        if len(r)<4:raise ValueError('Empty cross-section in trouser interval')
        row=[]
        for sample in (r,r[r[:,0]<0],r[r[:,0]>=0]):
            if len(sample)<3:raise ValueError('Expected a left and right side at every trouser section')
            low,high=np.quantile(sample,[.01,.99],axis=0)
            row.append([*(.5*(low+high)),*(.5*(high-low))])
        table.append(row)
    table=np.array(table)
    for i in range(2):
        padded=np.pad(table,((1,1),(0,0),(0,0)),mode='edge')
        table=(padded[:-2]+2*padded[1:-1]+padded[2:])/4
    return table


def orient(p,faces,yaw):
    center=(p.min(0)+p.max(0))/2
    base=p-center
    _,axes=np.linalg.eigh(base.T@base)
    z=axes[:,-1]
    if abs(z[2])>.94:z=np.array([0.,0.,1.])
    if z[np.argmax(abs(z))]<0:z=-z
    x=axes[:,-2]-z*(axes[:,-2]@z)
    x=unit(x)
    if abs(x[0])>.94:x=unit(np.array([1.,0,0])-z*z[0])
    if x[np.argmax(abs(x))]<0:x=-x
    y=unit(np.cross(z,x))
    basis=np.array([x,y,z])
    q=base@basis.T;h=np.ptp(q[:,2]);q/=h
    q[:,2]-=q[:,2].min()
    edges=mesh_edges(faces)
    rings=sections(q,edges,[.10,.18,.25,.75,.82,.90])
    if np.mean([gap(r) for r in rings[:3]])<np.mean([gap(r) for r in rings[3:]]):
        q[:,2]=1-q[:,2];q[:,1]*=-1;basis[1:]*=-1
    angle=math.radians(yaw)
    rot=np.array([[math.cos(angle),-math.sin(angle)],[math.sin(angle),math.cos(angle)]])
    q[:,:2]=q[:,:2]@rot.T
    return q,dict(world_axes=basis.tolist(),front_yaw_degrees=yaw,original_height=float(h))


class Legs:
    def __init__(self,body,rig,raw,faces,clearance,tailored=True):
        joints={b.name.split(':')[-1]:np.array(rig.matrix_world@b.head_local) for b in rig.data.bones}
        self.names={b.name.split(':')[-1]:b.name for b in rig.data.bones}
        self.origin=joints['Hips']
        x=unit(joints['LeftUpLeg']-joints['RightUpLeg'])
        z=self.origin-(joints['LeftFoot']+joints['RightFoot'])/2
        z=unit(z-x*(x@z))
        self.basis=np.stack((x,np.cross(z,x),z))
        j={k:(p-self.origin)@self.basis.T for k,p in joints.items()}
        self.body=(opt.world_vertices(body)-self.origin)@self.basis.T
        self.joints=j
        leglen=-.5*(j['LeftFoot'][2]+j['RightFoot'][2])
        self.bottom=-leglen+.035*leglen
        self.top=.048*leglen
        self.height=self.top-self.bottom
        body_norm=self.body.copy()
        body_norm[:,2]=(body_norm[:,2]-self.bottom)/self.height
        self.levels=np.linspace(.042,.89,77)
        src=sections(raw,mesh_edges(faces),self.levels)
        dst=sections(body_norm,mesh_edges(triangles(body)),self.levels)
        self.fork=crotch(src,self.levels)
        self.body_fork=crotch(dst,self.levels)
        target_fork=self.body_fork-(.112 if tailored else .022)
        kneez=.5*(j['LeftLeg'][2]+j['RightLeg'][2])
        self.landmark_src=[0,self.fork*.53,self.fork,1.]
        self.landmark_dst=[0,(kneez-self.bottom)/self.height,target_fork,1.]
        self.src=profile(src)
        btable=profile(dst)
        self.target_z=np.interp(self.levels,self.landmark_src,self.landmark_dst)
        self.dst=np.empty_like(self.src)
        for l in range(3):
            for k in range(4):
                self.dst[:,l,k]=np.interp(self.target_z,self.levels,btable[:,l,k])
        belt=self.levels>.84
        scale=np.mean(self.dst[belt,0,2:]+clearance,axis=0)/np.mean(self.src[belt,0,2:],axis=0)
        ease=np.interp(self.levels,[0,.07,.3,self.fork,.86,1],[.003,.018,.035,.012,.009,.003])
        ease*=self.height
        for l in range(3):
            self.dst[:,l,2:]=np.maximum(self.src[:,l,2:]*scale,
                                       self.dst[:,l,2:]+(clearance+ease)[:,None])
        self.meta=dict(source_crotch_fraction=self.fork,body_crotch_fraction=self.body_fork,
                       waistband_world=(self.origin+self.basis[2]*self.top).tolist(),
                       cuff_height_above_ankle_m=float(.035*leglen),
                       landmarks={k:joints[k].tolist() for k in ('Hips','LeftUpLeg','RightUpLeg','LeftLeg','RightLeg','LeftFoot','RightFoot')},
                       source_waist_section=self.src[-1,0].tolist(),source_cuff_sections=self.src[0,1:].tolist())

    def apertures(self,raw,faces):
        """Probe the central passage of both cuffs and waist at their respective ends."""
        bvh=tree(raw,faces);out={}
        for name,row,direction,z,depth in [('waist',self.src[-1,0],-1,1.03,.175),
                                         ('right_cuff',self.src[0,1],1,-.03,.105),
                                         ('left_cuff',self.src[0,2],1,-.03,.105)]:
            blocked=0
            for dx,dy in [(0,0),(-.24,0),(.24,0),(0,-.24),(0,.24)]:
                hit=bvh.ray_cast([row[0]+dx*row[2],row[1]+dy*row[3],z],[0,0,direction],depth)[0]
                blocked+=hit is not None
            out[name]=dict(clear_probes=5-blocked,probes=5)
        return out

    def map(self,p):
        z=p[:,2]
        mapped=[]
        for i in range(3):
            src=np.column_stack([np.interp(z,self.levels,c) for c in self.src[:,i,:].T])
            dst=np.column_stack([np.interp(z,self.levels,c) for c in self.dst[:,i,:].T])
            mapped.append(dst[:,:2]+(p[:,:2]-src[:,:2])*dst[:,2:]/np.maximum(src[:,2:],1e-5))
        h=np.clip((z-self.fork+.035)/.10,0,1)
        blend=(h*h*(3-2*h))[:,None]
        # A smooth cross-midline transition near the crotch preserves the saddle.
        weight=np.clip(.5+p[:,0]/.05,0,1)[:,None]
        legs=mapped[1]*(1-weight)+mapped[2]*weight
        xy=legs*(1-blend)+mapped[0]*blend
        height=self.bottom+self.height*np.interp(z,self.landmark_src,self.landmark_dst)
        return np.column_stack([xy,height])@self.basis+self.origin

    def waistband(self,p,vest):
        """Fit the band outside the vest hem with a common radial offset for local details."""
        q=(p-self.origin)@self.basis.T
        v=(opt.world_vertices(vest)-self.origin)@self.basis.T
        vtree=tree(v,triangles(vest))
        angle=np.arctan2(q[:,1],q[:,0])
        va=np.arctan2(v[:,1],v[:,0])
        bins=np.linspace(-np.pi,np.pi,80,endpoint=False)
        hem=[];roof=[]
        for a in bins:
            near=np.cos(va-a)>np.cos(.14)
            trouser=np.cos(angle-a)>np.cos(.14)
            hem.append(np.min(v[near,2]));roof.append(np.max(q[trouser,2]))
        def interp(data):
            sm=sum(np.roll(data,k) for k in (-2,-1,0,1,2))/5
            return np.interp(angle,bins,sm,period=2*np.pi)
        hem=interp(hem);roof=interp(roof)
        h=np.clip((q[:,2]-(self.top-.28*self.height))/(.235*self.height),0,1)
        q[:,2]+=.90*(hem+.032-roof)*h*h*(3-2*h)
        ease=np.clip((q[:,2]-hem+.075)/.075,0,1)
        ease=ease**2*(3-2*ease)
        radius=np.linalg.norm(q[:,:2],axis=1)
        delta=np.zeros(len(q))
        for i in np.flatnonzero(ease>0):
            ray=np.array([np.cos(angle[i]),np.sin(angle[i]),0.])
            origin=np.array([0,0,max(q[i,2],hem[i]+.010)])
            hit=vtree.ray_cast(origin+ray*self.height,-ray)[0]
            if hit is not None:
                delta[i]=max(0,np.dot(np.asarray(hit)-origin,ray)+.006-radius[i])
        # Apply the observed inward deficit to the whole band in an angular bin.
        band=[]
        for a in bins:
            sample=(np.cos(angle-a)>np.cos(.15))&(ease>.8)
            band.append(np.percentile(delta[sample],94) if sample.any() else 0.)
        expand=np.maximum(interp(band),delta*.9)*ease
        q[:,:2]*=(1+expand/np.maximum(radius,1e-5))[:,None]
        return q@self.basis+self.origin,ease

    def skin_rule(self,points):
        q=(points-self.origin)@self.basis.T
        bones=[k for k in ('Hips','Spine','Spine1','LeftUpLeg','LeftLeg','LeftFoot','RightUpLeg','RightLeg','RightFoot') if k in self.names]
        def restrict(w):
            below=q[:,2]<self.bottom+self.height*(self.body_fork-.018)
            for i,k in enumerate(bones):
                if k.startswith('Left'):w[below&(q[:,0]<0),i]=0
                if k.startswith('Right'):w[below&(q[:,0]>=0),i]=0
            return w
        return [self.names[k] for k in bones],restrict

    def soften_skin(self,p,raw,names,donors):
        """Regularize local body donors with long blends across the knee and hip."""
        q=(p-self.origin)@self.basis.T
        z=q[:,2];h=self.height
        def smooth(v):
            v=np.clip(v,0,1)
            return v*v*(3-2*v)
        join=self.bottom+self.height*self.landmark_dst[2]
        width=h*(.012+.135*smooth((z-join+.10*h)/(.23*h)))
        left=smooth(.5+q[:,0]/(2*width))
        band=np.zeros_like(donors)
        def add(b,w):
            band[:,names.index(self.names[b])]+=w
        for label,side in [('Left',left),('Right',1-left)]:
            ankle=self.joints[label+'Foot'][2]
            knee=self.joints[label+'Leg'][2]
            hip=self.joints[label+'UpLeg'][2]
            shin=smooth((z-ankle+.040*h)/(.115*h))
            thigh=smooth((z-knee+.135*h)/(.27*h))
            pelvis=smooth((z-hip+.255*h)/(.30*h))
            central=np.exp(-(q[:,0]/(.10*h))**2)*smooth((z-join+.045*h)/(.165*h))
            pelvis+=(1-pelvis)*central*.86
            add('Hips',side*pelvis)
            limb=side*(1-pelvis)
            add(label+'UpLeg',limb*thigh)
            add(label+'Leg',limb*(1-thigh)*shin)
            add(label+'Foot',limb*(1-thigh)*(1-shin))
        w=.92*band+.08*donors
        drop=np.argsort(w,axis=1)[:,:-4]
        np.put_along_axis(w,drop,0.,axis=1)
        return w/w.sum(1)[:,None]

    def template(self,budget):
        # The two inner half-rings meet along a front-to-back crotch seam.
        # Above it each leg contributes half the pelvis circumference.
        steps=max(16,4*int(math.sqrt(budget/6)/4))
        rows=max(12,int(budget/(4*steps)*.76)-2)
        hip_rows=max(4,int(budget/(2*steps)*.18))
        coords=[];faces=[];uvs=[];seam={}
        def vertex(p,key=None):
            if key is not None and key in seam:return seam[key]
            i=len(coords);coords.append(p)
            if key is not None:seam[key]=i
            return i
        def shape(z,l):
            return np.array([np.interp(z,self.levels,c) for c in self.src[:,l,:].T])
        for sign,l in [(-1,1),(1,2)]:
            last=[]
            for j,z in enumerate(np.linspace(.018,self.fork,rows+1)):
                cx,cy,rx,ry=shape(z,l);gx,gy,gr,gd=shape(z,0)
                fade=np.clip((z/self.fork-.79)/.21,0,1)**2
                ring=[]
                for k in range(steps):
                    a=2*math.pi*k/steps-math.pi/2;c,s=math.cos(a),math.sin(a)
                    inner=k>=steps//2 or k==0
                    q=np.array([cx+sign*rx*c,cy+ry*s,z])
                    saddle=np.array([gx+sign*gr*max(c,0),gy+gd*s,z-.042*max(-c,0)])
                    q=(1-fade)*q+fade*saddle
                    ring.append(vertex(q,('fork',k) if j==rows and inner else None))
                if last:
                    for k in range(steps):
                        f=[last[k],last[(k+1)%steps],ring[(k+1)%steps],ring[k]]
                        faces.append(f if sign>0 else f[::-1])
                        u0=.012 if sign<0 else .512
                        chart=[(u0+.476*kk/steps,.012+.66*jj/rows) for jj,kk in
                               [(j-1,k),(j-1,k+1),(j,k+1),(j,k)]]
                        uvs.append(chart if sign>0 else chart[::-1])
                last=ring
            last=ring[:steps//2+1]
            for j,z in enumerate(np.linspace(self.fork,.98,hip_rows+1)[1:]):
                cx,cy,rx,ry=shape(z,0);ring=[]
                for k in range(steps//2+1):
                    a=2*math.pi*k/steps-math.pi/2
                    ring.append(vertex([cx+sign*rx*math.cos(a),cy+ry*math.sin(a),z],
                                       ('hip',j,k) if k in (0,steps//2) else None))
                for k in range(len(ring)-1):
                    f=[last[k],last[k+1],ring[k+1],ring[k]]
                    faces.append(f if sign>0 else f[::-1])
                    u0=.012 if sign<0 else .512
                    chart=[(u0+.476*kk/(steps//2),.70+.285*jj/hip_rows) for jj,kk in
                           [(j,k),(j,k+1),(j+1,k+1),(j+1,k)]]
                    uvs.append(chart if sign>0 else chart[::-1])
                last=ring
        return np.array(coords),faces,uvs
