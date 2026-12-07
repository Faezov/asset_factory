"""Blender worker. Draft two continuous pattern panels on a measured rest torso."""
import hashlib
import json
import math
from pathlib import Path
import sys
import bpy
import numpy as np
from mathutils import Vector
from mathutils.bvhtree import BVHTree
from mathutils.kdtree import KDTree

ROOT=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(ROOT))
from pipelines.characters import optimized3d_v2 as opt
from pipelines.equipment.procedural_vest.leather import uv, BUCKLES

NX, NY, PIT = 48, 32, 19
SIDE_JOIN = 11


def unit(v):
    return v / max(np.linalg.norm(v),1e-12)


def triangles(mesh):
    mesh.data.calc_loop_triangles()
    arr=np.empty(len(mesh.data.loop_triangles)*3,np.int32)
    mesh.data.loop_triangles.foreach_get('vertices',arr)
    return arr.reshape(-1,3)


def tree(points,faces):
    return BVHTree.FromPolygons(points.tolist(),faces.tolist(),all_triangles=True)


class Torso:
    def __init__(self,body,rig):
        self.xyz=opt.world_vertices(body)
        self.faces=triangles(body)
        self.skin=tree(self.xyz,self.faces)
        self.names={b.name.split(':')[-1]:b.name for b in rig.data.bones}
        bones={k:np.asarray(rig.matrix_world@rig.data.bones[n].head_local) for k,n in self.names.items()}
        self.origin=bones['Hips']
        lateral=unit(bones['LeftArm']-bones['RightArm'])
        up=bones['Neck']-(bones['LeftFoot']+bones['RightFoot'])/2
        up=unit(up-(lateral@up)*lateral)
        self.axes=np.stack((lateral,np.cross(lateral,up),up))
        self.local=(self.xyz-self.origin)@self.axes.T
        self.j={k:self.axes@(v-self.origin) for k,v in bones.items()}
        self.h=self.j['Neck'][2]
        self.half=(self.j['LeftArm'][0]-self.j['RightArm'][0])/2
        self.low=-.075*self.h
        self.pit=self.j['Spine2'][2]-.057*self.h
        self.local_skin=tree(self.local,self.faces)
        # Sagittal support polygons remain closed at the cut below the head.
        # Sampling the outer support bridges grooves in the pectorals and back.
        angles=np.linspace(0,math.tau,96,endpoint=False)
        self.lines=np.column_stack((np.cos(angles),np.sin(angles)))
        self.stations=np.linspace(-self.half*1.12,self.half*1.12,91)
        upper=self.local[(self.local[:,2]>self.pit-.32*self.h)&(self.local[:,2]<self.h*1.09)]
        self.support=[]
        for x in self.stations:
            near=upper[abs(upper[:,0]-x)<self.half*.056,1:]
            if len(near)<6: raise ValueError('Insufficient sagittal torso samples')
            self.support.append((near@self.lines.T).max(axis=0))
        self.support=np.array(self.support)
        groups={g.index:g.name.split(':')[-1] for g in body.vertex_groups}
        self.allowed=[k for k in self.names if k=='Hips' or k.startswith('Spine') or k in ('Neck','LeftShoulder','RightShoulder')]
        self.weights=np.zeros((len(self.xyz),len(self.allowed)))
        for v in body.data.vertices:
            for g in v.groups:
                key=groups[g.group]
                if key not in self.allowed:
                    if key=='Head': key='Neck'
                    elif any(s in key for s in ('Arm','Hand')): key=('Left' if key.startswith('Left') else 'Right')+'Shoulder'
                    else: key='Hips'
                self.weights[v.index,self.allowed.index(key)]+=g.weight
        self.kd=KDTree(len(self.xyz))
        for i,p in enumerate(self.xyz): self.kd.insert(p,i)
        self.kd.balance()

    def center(self,z):
        spine=[self.j[k] for k in ('Hips','Spine','Spine1','Spine2','Neck')]
        center=np.array([np.interp(z,[v[2] for v in spine],[v[i] for v in spine]) for i in range(2)]+[z])
        end=[self.local_skin.ray_cast(center,(0,sign,0))[0] for sign in (-1,1)]
        if any(v is None for v in end): raise ValueError('Torso centre is outside the body')
        center[1]=(end[0][1]+end[1][1])/2
        return center

    def ring(self,z):
        center=self.center(z)
        angles=np.linspace(-math.pi,math.pi,128,endpoint=False)
        direction=np.stack((np.sin(angles),np.cos(angles),np.zeros_like(angles)),axis=1)
        radii=np.array([self.local_skin.ray_cast(center,d)[3] for d in direction],float)
        if not np.all(np.isfinite(radii)): raise ValueError('Incomplete torso section at requested hem or underarm')
        # Bridge abdominal grooves and flatten the concavity between the pectorals.
        smooth=sum(np.roll(radii,k) for k in range(-5,6))/11
        return angles,np.maximum(smooth,radii),center

    def draft(self):
        panels=np.zeros((2,NY+1,NX+1,3))
        svals=np.linspace(-1,1,NX+1)
        for row in range(PIT+1):
            frac=row/PIT
            z=self.low+frac*(self.pit-self.low)
            angles,rad,center=self.ring(z)
            for panel in range(2):
                theta=svals*math.pi/2 if panel==0 else math.pi-svals*math.pi/2
                dist=np.interp(theta,angles,rad,period=2*math.pi)
                panels[panel,row]=center+dist[:,None]*np.column_stack((np.sin(theta),np.cos(theta),theta*0))
        y_shoulder=(self.j['LeftArm'][1]+self.j['RightArm'][1])/2
        for panel in range(2):
            side=1 if panel==0 else -1
            for row in range(PIT+1,NY+1):
                f=(row-PIT)/(NY-PIT)
                for i,s in enumerate(svals):
                    base=panels[panel,PIT,i]
                    # Upper panel turns from chest to shoulder crown. The two
                    # panels share the crown only outside the neck opening.
                    neck=min(abs(s)/(.5833333333333334),1)
                    neck=neck**2*(3-2*neck)
                    angle=math.radians((44 if panel==0 else 62)*(1-neck)+90*neck)*f
                    x=(1-f)*base[0]+f*.80*self.half*s
                    pivot=np.array([x,(1-f)*self.center_pit[1]+f*y_shoulder,self.pit])
                    direction=np.array([0,side*math.cos(angle),math.sin(angle)])
                    j=np.clip(np.searchsorted(self.stations,x)-1,0,len(self.stations)-2)
                    blend=np.clip((x-self.stations[j])/(self.stations[j+1]-self.stations[j]),0,1)
                    support=(1-blend)*self.support[j]+blend*self.support[j+1]
                    dots=self.lines@direction[1:]
                    cut=dots>1e-5
                    radius=((support[cut]-self.lines[cut]@pivot[1:])/dots[cut]).min()
                    panels[panel,row,i]=pivot+direction*max(0.,radius)
        # A stiff front bridges the centre of the chest. Read panel rows at
        # common heights so the straps run across the chest in rest space.
        for row in range(PIT-3,NY-2):
            front=panels[0,row,:,1]
            spread=NX//4
            for span in range(2,spread+1):
                bridge=.5*(front[:-2*span]+front[2*span:])
                front[span:-span]=np.maximum(front[span:-span],bridge)
        drafted=panels.copy()
        for side in range(2):
            for i in range(NX+1):
                column=panels[side,:,i]
                height=np.maximum.accumulate(column[:,2])
                rail=min(self.j['Spine2'][2],height[-1]-.05*self.h)
                levels=np.interp(np.linspace(0,1,NY+1),[0,.72,1],[height[0],rail,height[-1]])
                for axis in range(3):
                    drafted[side,:,i,axis]=np.interp(levels,height,column[:,axis])
                drafted[side,-1,i]=column[-1]
        # Open the lateral seam below the axilla. Cubic easing gives the
        # front and back patterns a rounded cut as the arm swings beside them.
        for j in range(NY+1):
            t=j/NY
            start=SIDE_JOIN/NY
            knots=[start,.43,.55,.65,.77,.91,1.]
            cuts=[0.,.25,.38,.38,.26,.095,0.]
            k=np.clip(np.searchsorted(knots,t)-1,0,len(knots)-2)
            fade=np.clip((t-knots[k])/(knots[k+1]-knots[k]),0,1)
            ease=fade*fade*(3-2*fade)
            cut=cuts[k]*(1-ease)+cuts[k+1]*ease
            inner_s=svals*(1-cut*abs(svals)**1.25)
            for side in range(2):
                for axis in range(3):
                    panels[side,j,:,axis]=np.interp(inner_s,svals,drafted[side,j,:,axis])
        return panels@self.axes+self.origin

    def transfer(self,p):
        close=self.kd.find_n(p,16)
        w=np.zeros(len(self.allowed))
        for _,idx,d in close:
            w+=self.weights[idx]/max(d,.018*self.h)**3
        top=np.argsort(w)[-4:]
        result=np.zeros_like(w)
        result[top]=w[top]/sum(w[top])
        return result


def leather_material(name,rgb,roughness,metal=0):
    m=bpy.data.materials.new(name)
    m.use_nodes=True
    shader=m.node_tree.nodes.get('Principled BSDF')
    for k,v in [('Base Color',(*rgb,1)),('Roughness',roughness),('Metallic',metal)]:
        shader.inputs[k].default_value=v
    m.diffuse_color=(*rgb,1)
    return m,shader


def make_vest(torso,rig,clearance,thickness,maps):
    torso.center_pit=torso.center(torso.pit)
    raw=torso.draft()
    vertices=[]; faces=[]; texcoords=[]; material=[]
    charts=np.zeros((2,NY+1,NX+1),int)
    def face(ids,coords,mat):
        faces.append(tuple(ids));texcoords.append(coords);material.append(mat)
    for side in range(2):
        for row in range(NY+1):
            for i in range(NX+1):
                shared=(row<=SIDE_JOIN and i in (0,NX)) or (row==NY and abs(i-NX//2)>=round(NX*7/24))
                if shared and side:
                    charts[side,row,i]=charts[0,row,i]
                else:
                    charts[side,row,i]=len(vertices)
                    vertices.append(raw[side,row,i])
        for j in range(NY):
            for i in range(NX):
                coords=[(j,i),(j,i+1),(j+1,i+1),(j+1,i)]
                if side: coords.reverse()
                face([charts[side,a,b] for a,b in coords],
                     [uv(side,2*b/NX-1,a/NY) for a,b in coords],0)
    outer_faces=len(faces)
    outer=np.array(vertices)
    n=len(outer)
    links={}; neighbors=[set() for _ in outer]
    for f in faces:
        for a,b in zip(f,(*f[1:],f[0])):
            neighbors[a].add(b);neighbors[b].add(a)
            key=tuple(sorted((a,b)))
            if key in links: links[key]=None
            else: links[key]=(a,b)
    border=[pair for pair in links.values() if pair]
    for _ in range(5):
        mean=np.array([outer[list(ids)].mean(axis=0) for ids in neighbors])
        outer=.65*outer+.35*mean
    normals=np.zeros_like(outer)
    for f in faces:
        a,b,c,d=outer[list(f)]
        normal=np.cross(b-a,c-a)+np.cross(c-a,d-a)
        normals[list(f)]+=normal
    normals/=np.maximum(np.linalg.norm(normals,axis=1,keepdims=True),1e-9)
    inner=outer.copy()
    for i,p in enumerate(inner):
        hit,norm,_,_=torso.skin.find_nearest(p)
        normal=np.asarray(norm)
        delta=np.dot(p-hit,normal)
        inner[i]+=normal*max(0,clearance-delta)
    outer=inner+normals*thickness
    base_weights=np.array([torso.transfer(p) for p in inner])
    weights=list(base_weights)+list(base_weights)
    vertices=list(outer)+list(inner)
    for f,coords in list(zip(faces,texcoords)):
        face([i+n for i in reversed(f)],list(reversed(coords)),1)
    for a,b in border:
        face((b,a,a+n,b+n),[(0,0),(1,0),(1,1),(0,1)],1)

    def on_front(s,t):
        x=np.clip((s+1)*NX/2,0,NX-1e-8); y=np.clip(t*NY,0,NY-1e-8)
        i,j=int(x),int(y)
        ids=charts[0,j:j+2,i:i+2].ravel()
        dx,dy=x-i,y-j
        mix=np.array([(1-dx)*(1-dy),dx*(1-dy),(1-dx)*dy,dx*dy])
        return mix@outer[ids],unit(mix@normals[ids]),mix@base_weights[ids]

    def tube(path,radius,w,closed=True):
        start=len(vertices); count=8
        for k,(p,norm) in enumerate(path):
            prev=path[(k-1)%len(path) if closed else max(k-1,0)][0]
            nxt=path[(k+1)%len(path) if closed else min(k+1,len(path)-1)][0]
            side=unit(np.cross(nxt-prev,norm))
            normal=unit(np.cross(side,nxt-prev))
            for angle in np.arange(count)*math.tau/count:
                vertices.append(p+radius*(math.cos(angle)*normal+math.sin(angle)*side));weights.append(w)
        for k in range(len(path) if closed else len(path)-1):
            for j in range(count):
                ids=[start+kk*count+jj for kk,jj in [(k,j),(k,(j+1)%count),((k+1)%len(path),(j+1)%count),((k+1)%len(path),j)]]
                face(ids,[(0,0),(1,0),(1,1),(0,1)],2)
        if not closed:
            for k in (0,len(path)-1):
                ids=[start+k*count+j for j in range(count)]
                if k: ids.reverse()
                face(ids,[(.5+.45*math.cos(j*math.tau/count),.5+.45*math.sin(j*math.tau/count)) for j in range(count)],2)

    # Three solid brass frames and tongues stand proud of the textured placket.
    for t in BUCKLES:
        _,_,w=on_front(-.016,t);w[np.argsort(w)[:-4]]=0;w/=w.sum()
        def pin(s,v):
            pos,normal,_=on_front(s,v)
            return pos+normal*thickness*.86,normal
        corners=[]
        for a in np.arange(32)*math.tau/32:
            c,s=math.cos(a),math.sin(a)
            corners.append(pin(-.018+.073*np.sign(c)*abs(c)**.42,t+.024*np.sign(s)*abs(s)**.42))
        tube(corners,.0039*torso.h,w)
        tube([pin(s,t+.001) for s in np.linspace(-.019,.066,5)],.0031*torso.h,w,False)
        for s,v in [(-.236,t-.009),(-.236,t+.009)]:
            center,normal,donor=on_front(s,v)
            donor[np.argsort(donor)[:-4]]=0
            donor/=donor.sum()
            horizontal=unit(on_front(s+.005,v)[0]-center)
            vertical=unit(np.cross(normal,horizontal))
            start=len(vertices)
            radius=.0067*torso.h
            for ring,rise in [(1.,.10),(.83,.48),(.32,.68)]:
                for a in np.arange(10)*math.tau/10:
                    vertices.append(center+radius*(ring*(math.cos(a)*horizontal+math.sin(a)*vertical)+rise*normal))
                    weights.append(donor)
            for k in range(2):
                for j in range(10):
                    face([start+k*10+j,start+k*10+(j+1)%10,start+(k+1)*10+(j+1)%10,start+(k+1)*10+j],
                         [(0,0),(1,0),(1,1),(0,1)],2)
            for k in (0,2):
                ids=[start+k*10+j for j in range(10)]
                if not k: ids.reverse()
                face(ids,[(.5+.45*math.cos(j*math.tau/10),.5+.45*math.sin(j*math.tau/10)) for j in range(10)],2)
    inv=np.asarray(rig.matrix_world.inverted())
    local=np.asarray(vertices)@inv[:3,:3].T+inv[:3,3]
    mesh=bpy.data.meshes.new('Leather vest pattern')
    mesh.from_pydata(local.tolist(),[],faces);mesh.update()
    obj=bpy.data.objects.new('Leather Vest',mesh);bpy.context.collection.objects.link(obj)
    obj.parent=rig
    obj['outer_vertices']=n;obj['outer_faces']=outer_faces
    obj['shell_boundary_edges']=len(border)
    coat,shader=leather_material('Oiled chestnut leather',(.24,.10,.05),.62)
    for filename,color in [('Leather.png',True),('Grain.png',False)]:
        im=bpy.data.images.load(str(maps/filename));im.pack()
        node=coat.node_tree.nodes.new('ShaderNodeTexImage');node.image=im
        if color: coat.node_tree.links.new(node.outputs['Color'],shader.inputs['Base Color'])
        else:
            im.colorspace_settings.name='Non-Color'
            normal=coat.node_tree.nodes.new('ShaderNodeNormalMap');normal.inputs['Strength'].default_value=.60
            coat.node_tree.links.new(node.outputs['Color'],normal.inputs['Color'])
            coat.node_tree.links.new(normal.outputs['Normal'],shader.inputs['Normal'])
    lining,_=leather_material('Cut leather and lining',(.077,.034,.020),.83)
    brass,_=leather_material('Aged brass',(.42,.24,.082),.39,.83)
    for m in (coat,lining,brass): mesh.materials.append(m)
    layer=mesh.uv_layers.new(name='VestPattern')
    for poly,coords,mat in zip(mesh.polygons,texcoords,material):
        poly.material_index=mat
        poly.use_smooth=mat!=1 or poly.index<2*outer_faces
        for loop,st in zip(poly.loop_indices,coords): layer.data[loop].uv=st
    groups=[obj.vertex_groups.new(name=torso.names[k]) for k in torso.allowed]
    for i,w in enumerate(weights):
        for g in np.flatnonzero(w>0): groups[g].add([i],float(w[g]),'REPLACE')
    modifier=obj.modifiers.new('Character skeleton','ARMATURE');modifier.object=rig
    return obj


def main():
    src,out,review,clearance,thickness=sys.argv[sys.argv.index('--')+1:]
    src,out,review=map(Path,(src,out,review))
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.context.scene.render.fps=30
    bpy.ops.import_scene.gltf(filepath=str(src),disable_bone_shape=True)
    rig,body=opt.get_character();rig.data.pose_position='REST';bpy.context.view_layer.update()
    torso=Torso(body,rig)
    vest=make_vest(torso,rig,float(clearance),float(thickness),review/'maps')
    rig.data.pose_position='POSE'
    scene=bpy.context.scene
    lo,hi=opt.clip_range(rig);scene.frame_start=math.ceil(lo);scene.frame_end=math.floor(hi)
    scene.frame_set(scene.frame_start)
    bpy.ops.object.select_all(action='DESELECT')
    vest.select_set(True);bpy.context.view_layer.objects.active=vest
    for screen in bpy.data.screens:
        for area in screen.areas:
            if area.type=='VIEW_3D':
                space=area.spaces.active;space.overlay.show_overlays=False
                space.shading.type='MATERIAL'
                space.region_3d.view_location=Vector((torso.j['Spine1']@torso.axes)+torso.origin)
                space.region_3d.view_distance=torso.h*2.65
                space.region_3d.view_rotation=Vector((.35,-1,.07)).to_track_quat('Z','Y')
    bpy.ops.file.pack_all()
    bpy.ops.wm.save_as_mainfile(filepath=str(review/'dressed_character.blend'))
    bpy.data.objects.remove(body,do_unlink=True)
    bpy.ops.outliner.orphans_purge(do_recursive=True)
    bpy.ops.wm.save_as_mainfile(filepath=str(out/'vest.blend'))
    bpy.ops.export_scene.gltf(filepath=str(out/'vest.glb'),export_format='GLB',export_animations=True,
                              export_skins=True,export_anim_slide_to_zero=True,export_force_sampling=True)
    provenance=dict(source_sha256=hashlib.sha256(src.read_bytes()).hexdigest(),clearance_m=float(clearance),
                    thickness_m=float(thickness),rest_joints_world={k:(v@torso.axes+torso.origin).tolist() for k,v in torso.j.items()})
    (review/'draft.json').write_text(json.dumps(provenance,indent=2))
    with (review/'progress.md').open('a') as f:
        f.write('\nSaved the dressed scene, garment library blend and skinned vest GLB. The shell and all three buckles are one removable object. Validation and image review follow.\n')

if __name__=='__main__': main()
