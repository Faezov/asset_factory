"""Shared Blender operations for fitting, binding and viewing removable equipment."""
import math
from pathlib import Path

import bpy
import numpy as np
from mathutils import Vector
from mathutils.kdtree import KDTree

from pipelines.characters import optimized3d_v2 as opt
from pipelines.equipment.procedural_vest.mesh import triangles, tree, unit
from shared.blender_scene import studio


def load(path, empty=False):
    if empty:
        bpy.ops.wm.read_factory_settings(use_empty=True)
        bpy.context.scene.render.fps=30
    before=set(bpy.context.scene.objects)
    bpy.ops.import_scene.gltf(filepath=str(path),disable_bone_shape=True)
    return set(bpy.context.scene.objects)-before


def draw(folder, targets, tag, angles=None):
    """Render with common lighting, a tight garment crop and a repeatable view."""
    folder.mkdir(parents=True,exist_ok=True)
    scene=bpy.context.scene
    before=set(scene.objects)
    camera,lights=studio(scene)
    scene.render.resolution_x=scene.render.resolution_y=560
    scene.cycles.samples=10
    p=np.vstack([opt.world_vertices(ob) for ob in targets])
    center=Vector((p.min(0)+p.max(0))/2)
    h=max(np.ptp(p[:,2]),np.ptp(p[:,0]))
    camera.data.ortho_scale=h*1.13
    for name,angle in angles or [('front',0),('side',90),('back',180),('quarter',32)]:
        a=math.radians(angle)
        front=Vector((math.sin(a),-math.cos(a),0))
        right=Vector((math.cos(a),math.sin(a),0))
        up=Vector((0,0,1))
        camera.location=center+(front+up*.045)*h*3
        camera.rotation_euler=(center-camera.location).to_track_quat('-Z','Y').to_euler()
        for lamp,x,y,z,power,size in lights:
            lamp.location=center+(x*right+y*front+z*up)*h
            lamp.rotation_euler=(center-lamp.location).to_track_quat('-Z','Y').to_euler()
            lamp.data.energy=power*h*h
            lamp.data.size=size*h
        scene.render.filepath=str(folder/f'{tag}_{name}.png')
        bpy.ops.render.render(write_still=True)
    for ob in set(scene.objects)-before: bpy.data.objects.remove(ob,do_unlink=True)


def set_world_points(mesh,rig,points):
    from mathutils import Matrix
    inv=np.asarray(rig.matrix_world.inverted())
    coords=points@inv[:3,:3].T+inv[:3,3]
    mesh.parent=rig
    mesh.matrix_parent_inverse=Matrix.Identity(4)
    mesh.matrix_basis=Matrix.Identity(4)
    mesh.data.vertices.foreach_set('co',np.asarray(coords,dtype=np.float32).ravel())
    mesh.data.update()
    bpy.context.view_layer.update()


def bind(mesh,rig,points,names,weights):
    set_world_points(mesh,rig,points)
    mesh.vertex_groups.clear()
    groups=[mesh.vertex_groups.new(name=name) for name in names]
    for i,row in enumerate(weights):
        for j in np.flatnonzero(row>0): groups[j].add([i],float(row[j]),'REPLACE')
    mod=mesh.modifiers.new('Original skeleton','ARMATURE')
    mod.object=rig


def skin_weights(body,points,allowed,filter_weights):
    coords=opt.world_vertices(body)
    kd=KDTree(len(coords))
    for i,p in enumerate(coords): kd.insert(p,i)
    kd.balance()
    source=np.zeros((len(coords),len(allowed)))
    for v in body.data.vertices:
        for g in v.groups:
            name=body.vertex_groups[g.group].name
            if name in allowed: source[v.index,allowed.index(name)]+=g.weight
    out=np.zeros((len(points),len(allowed)))
    for i,p in enumerate(points):
        for _,j,d in kd.find_n(p,10):
            out[i]+=source[j]/max(d,.004)**2
    out=filter_weights(out)
    top=np.argsort(out,axis=1)[:,-4:]
    sparse=np.zeros_like(out)
    np.put_along_axis(sparse,top,np.take_along_axis(out,top,axis=1),axis=1)
    total=sparse.sum(1)
    if (total<1e-10).any(): raise ValueError('No anatomical skin donors at part of the garment')
    return sparse/total[:,None]


def distances(bvh,p):
    """Nearest distance, with ray parity resolving ambiguous edge/vertex normals."""
    signed=np.empty(len(p)); normals=np.empty_like(p)
    directions=[Vector(d).normalized() for d in ((1,.173,.119),(.071,1,.157),(.101,.133,1))]
    def inside(point,ray):
        pos=Vector(point);count=0
        for _ in range(48):
            hit,_,_,_=bvh.ray_cast(pos,ray)
            if hit is None:break
            count+=1;pos=hit+ray*1e-6
        return count%2==1
    for i,v in enumerate(p):
        hit,normal,_,dist=bvh.find_nearest(v)
        offset=v-np.asarray(hit)
        nearest_inside=offset@np.asarray(normal)<0
        parity=inside(v,directions[0])
        if parity!=nearest_inside:
            parity=(int(parity)+sum(inside(v,ray) for ray in directions[1:]))>=2
        sign=-1 if parity else 1
        normals[i]=sign*offset/dist if dist>1e-6 else np.asarray(normal)
        signed[i]=sign*dist
    return signed,normals


def graph_field(p,faces,vectors,steps=3):
    edges=np.vstack([faces[:,[0,1]],faces[:,[1,2]],faces[:,[2,0]]])
    edges=np.unique(np.sort(edges,axis=1),axis=0)
    a,b=np.concatenate([edges,edges[:,::-1]]).T
    count=np.bincount(a,minlength=len(p)).clip(1)
    field=vectors.copy()
    for _ in range(steps):
        sums=np.zeros_like(p);np.add.at(sums,a,field[b])
        field=.50*field+.50*sums/count[:,None]
    return field


def clear_surface(p,faces,bvh,clearance):
    p=p.copy()
    for _ in range(4):
        d,n=distances(bvh,p)
        v=np.clip(clearance-d,0,.045)[:,None]*n
        p+=.6*v+.4*graph_field(p,faces,v)
    return p


def attach(path,rig):
    existing_actions=set(bpy.data.actions)
    added=load(path)
    part,=[o for o in added if o.type=='MESH']
    transport,=[o for o in added if o.type=='ARMATURE']
    if set(b.name for b in rig.data.bones)!=set(b.name for b in transport.data.bones):
        raise ValueError('Equipment uses different joint names')
    world=part.matrix_world.copy()
    part.parent=rig;part.matrix_world=world
    part.modifiers[0].object=rig
    for o in added-{part}: bpy.data.objects.remove(o,do_unlink=True)
    for action in set(bpy.data.actions)-existing_actions: bpy.data.actions.remove(action)
    bpy.context.view_layer.update()
    return part


def export_piece(piece,rig,path):
    bpy.ops.object.select_all(action='DESELECT')
    piece.select_set(True);rig.select_set(True)
    root=rig.parent
    while root:
        root.select_set(True);root=root.parent
    bpy.context.view_layer.objects.active=piece
    bpy.ops.export_scene.gltf(filepath=str(path),export_format='GLB',use_selection=True,
        export_skins=True,export_animations=True,export_force_sampling=True,export_anim_slide_to_zero=True)
