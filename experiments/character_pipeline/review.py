"""Headless stage inspection: textured turntable, posed views, bone projection and edge strain."""
import argparse
import json
import math
import sys
from pathlib import Path

import bpy
import numpy as np
from bpy_extras.object_utils import world_to_camera_view
from mathutils import Vector

HERE = Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parents[1]))
import optimized3d_v2 as opt

ANGLES = [('front', 0), ('side', 90), ('back', 180), ('quarter', 32)]


def array(data, key, width, dtype):
    values=np.empty(len(data)*width,dtype)
    data.foreach_get(key,values)
    return values.reshape(-1,width)


def imported(path):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene=bpy.context.scene
    scene.render.fps=30
    if path.suffix=='.fbx':
        bpy.ops.import_scene.fbx(filepath=str(path))
    else:
        bpy.ops.import_scene.gltf(filepath=str(path),disable_bone_shape=True)
    scene.render.fps=30
    bpy.context.view_layer.update()
    mesh,=[o for o in scene.objects if o.type=='MESH']
    rig=next((o for o in scene.objects if o.type=='ARMATURE'),None)
    return scene,mesh,rig


def studio(scene):
    scene.render.engine='CYCLES'
    scene.cycles.samples=12
    scene.cycles.use_denoising=True
    prefs=bpy.context.preferences.addons['cycles'].preferences
    try:
        prefs.compute_device_type='OPTIX'
        prefs.refresh_devices()
        cards=[d for d in prefs.devices if d.type=='OPTIX']
        if cards:
            for d in prefs.devices: d.use=d in cards
            scene.cycles.device='GPU'
    except (RuntimeError,TypeError): pass
    scene.render.resolution_x=scene.render.resolution_y=680
    scene.render.resolution_percentage=100
    scene.render.image_settings.color_mode='RGB'
    scene.world=bpy.data.worlds.new('Neutral studio')
    scene.world.color=(.27,.27,.27)
    scene.view_settings.view_transform='AgX'
    cam=bpy.data.cameras.new('Orthographic')
    ob=bpy.data.objects.new('Orthographic',cam)
    scene.collection.objects.link(ob)
    scene.camera=ob
    cam.type='ORTHO'
    lights=[]
    for x,y,z,power,size in [(-1,1.7,1.7,185,1.3),(1.6,1,.7,85,1.5),(.6,-1.6,1.3,150,1.2)]:
        data=bpy.data.lights.new('Softbox','AREA')
        lamp=bpy.data.objects.new('Softbox',data)
        scene.collection.objects.link(lamp)
        lights.append((lamp,x,y,z,power,size))
    return ob,lights


def draw(scene,mesh,rig,out,tag,angles,height,cam,lights,close=False):
    p=opt.world_vertices(mesh)
    lo,hi=p.min(0),p.max(0)
    center=Vector((lo+hi)/2)
    # Head bounds track walking and include the ears and neck in the close-up.
    if close:
        head=p[p[:,2]>hi[2]-.125*height]
        center=Vector((head.min(0)+head.max(0))/2)
    lighting_center=Vector((lo+hi)/2)
    cam.data.ortho_scale=height*(.212 if close else 1.13)
    axes={}
    for name,angle in angles:
        a=math.radians(angle)
        front=Vector((math.sin(a),-math.cos(a),0))
        right=Vector((math.cos(a),math.sin(a),0))
        up=Vector((0,0,1))
        cam.location=center+(front+up*(.05 if name=='quarter' else 0))*height*3
        cam.rotation_euler=(center-cam.location).to_track_quat('-Z','Y').to_euler()
        for lamp,x,y,z,power,size in lights:
            lamp.location=lighting_center+(x*right+y*front+z*up)*height
            lamp.rotation_euler=(lighting_center-lamp.location).to_track_quat('-Z','Y').to_euler()
            lamp.data.energy=power*height**2
            lamp.data.size=size*height
        path=out/f'{tag}_{name}.png'
        scene.render.filepath=str(path)
        bpy.ops.render.render(write_still=True)
        if rig and tag=='rest' and name in ('front','side'):
            def project(v):
                s=world_to_camera_view(scene,cam,rig.matrix_world@v)
                return [s.x*680,(1-s.y)*680]
            axes[name]={b.name:[project(b.head_local),project(b.tail_local)] for b in rig.data.bones}
    return axes


def metrics(mesh,rig,rest):
    data=mesh.data
    data.calc_loop_triangles()
    tri=array(data.loop_triangles,'vertices',3,np.int32)
    # Coincident glTF UV seam vertices describe one geometric surface.
    _,weld=np.unique(np.round(rest,7),axis=0,return_inverse=True)
    faces=weld.ravel()[tri]
    links=np.concatenate((faces[:,[0,1]],faces[:,[1,2]],faces[:,[2,0]]))
    links.sort(axis=1)
    _,degree=np.unique(links,axis=0,return_counts=True)
    result=dict(vertices=len(rest),triangles=len(tri),uv_layers=data.uv_layers.keys(),
        bounds=[rest.min(0).tolist(),rest.max(0).tolist()],boundary_edges=int(np.sum(degree==1)),
        nonmanifold_over_two=int(np.sum(degree>2)),textures={n.image.name:list(n.image.size)
        for mat in data.materials if mat and mat.node_tree for n in mat.node_tree.nodes if n.type=='TEX_IMAGE' and n.image})
    if not rig: return result
    result['bones']=len(rig.data.bones)
    groups={g.index for g in mesh.vertex_groups if g.name in rig.data.bones}
    counts=[sum(g.group in groups and g.weight>1e-8 for g in v.groups) for v in data.vertices]
    result.update(unweighted=counts.count(0),max_influences=max(counts),over_four=sum(x>4 for x in counts))
    edges=array(data.edges,'vertices',2,np.int32)
    h=np.ptp(rest[:,2])
    lengths=np.linalg.norm(rest[edges[:,0]]-rest[edges[:,1]],axis=1)
    use=lengths>h*1e-5
    edges=edges[use]; lengths=lengths[use]
    mid=(rest[edges[:,0]]+rest[edges[:,1]])*.5
    masks={'all':slice(None)}
    for label,bone in [('shoulder','Arm'),('elbow','ForeArm'),('hip','UpLeg'),('knee','Leg')]:
        joints=np.array([rig.matrix_world@b.head_local for b in rig.data.bones if b.name.split(':')[-1] in ('Left'+bone,'Right'+bone)])
        if len(joints):
            masks[label]=np.min([np.linalg.norm(mid-j,axis=1) for j in joints],axis=0)<.058*h
    lo,hi=opt.clip_range(rig)
    rig.data.pose_position='POSE'
    frames={}
    for f in range(math.ceil(lo),math.floor(hi)+1):
        bpy.context.scene.frame_set(f)
        p=opt.world_vertices(mesh)
        ratio=np.linalg.norm(p[edges[:,0]]-p[edges[:,1]],axis=1)/lengths
        frames[f]={}
        for label,ix in masks.items():
            r=ratio[ix]
            if len(r):
                frames[f][label]=dict(p95_abs_pct=float(np.percentile(abs(r-1)*100,95)),p99_abs_pct=float(np.percentile(abs(r-1)*100,99)),
                    max_ratio=float(r.max()),over_1_5_pct=float(100*np.mean(r>1.5)),under_0_5_pct=float(100*np.mean(r<.5)))
    result.update(frames=frames,clip_range=[lo,hi],rest_joints={b.name:(rig.matrix_world@b.head_local)[:] for b in rig.data.bones})
    return result


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('model',type=Path)
    parser.add_argument('label')
    a=parser.parse_args(sys.argv[sys.argv.index('--')+1:])
    out=HERE/a.label
    out.mkdir(exist_ok=True)
    scene,mesh,rig=imported(a.model.resolve())
    if rig: rig.data.pose_position='REST'
    bpy.context.view_layer.update()
    rest=opt.world_vertices(mesh)
    h=np.ptp(rest[:,2])
    cam,lights=studio(scene)
    axes=draw(scene,mesh,rig,out,'rest',ANGLES,h,cam,lights)
    draw(scene,mesh,rig,out,'face',[ANGLES[0],ANGLES[-1]],h,cam,lights,True)
    report=metrics(mesh,rig,rest)
    if rig:
        lo,hi=report['clip_range']
        for i,t in enumerate([.10,.36,.62,.86]):
            opt.at_frame(scene,lo+(hi-lo)*t)
            draw(scene,mesh,rig,out,f'walk{i}',ANGLES if i==1 else [ANGLES[-1]],h,cam,lights)
    (out/'metrics.json').write_text(json.dumps(report,indent=2))
    if axes: (out/'projected_joints.json').write_text(json.dumps(axes,indent=2))


if __name__=='__main__': main()
