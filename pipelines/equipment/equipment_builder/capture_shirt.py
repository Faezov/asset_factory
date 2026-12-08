"""Capture skinned world geometry for fixed-camera coverage tests in a scratch scene."""
import sys
from pathlib import Path
import json
import bpy
import numpy as np
from mathutils import Quaternion,Vector
sys.path.insert(0,str(Path(__file__).resolve().parents[3]))
from pipelines.equipment.equipment_builder.common import opt,triangles,tree
from pipelines.equipment.procedural_vest.review import edge_ids,length,strain


def running(rig,path):
    """Apply FBX world rotation deltas to the homologous target rest bones, in place."""
    scene=bpy.context.scene
    rig.animation_data_clear()
    before=set(scene.objects)
    bpy.ops.import_scene.fbx(filepath=str(path),use_anim=True)
    source,=[o for o in set(scene.objects)-before if o.type=='ARMATURE']
    bones={b.name.split(':')[-1]:b for b in source.data.bones}
    dest=list(rig.data.bones)
    if any(b.name.split(':')[-1] not in bones for b in dest):
        raise ValueError('Held-out motion is missing one or more target joints')
    sr=source.matrix_world.to_quaternion()
    tr=rig.matrix_world.to_quaternion()
    rest={b.name:b.matrix_local.to_quaternion() for b in dest}
    first,last=source.animation_data.action.frame_range
    for frame in range(round(first),round(last)+1):
        scene.frame_set(frame);wanted={}
        for b in dest:
            name=b.name.split(':')[-1]
            donor=bones[name]
            delta=(sr@source.pose.bones[donor.name].matrix.to_quaternion()
                   @donor.matrix_local.to_quaternion().inverted()@sr.inverted())
            wanted[b.name]=tr.inverted()@delta@tr@rest[b.name]
        for b in dest:
            parent=b.parent
            rel=rest[parent.name].inverted()@rest[b.name] if parent else rest[b.name]
            local=wanted[parent.name].inverted()@wanted[b.name] if parent else wanted[b.name]
            pb=rig.pose.bones[b.name]
            pb.location=(0,0,0);pb.scale=(1,1,1);pb.rotation_mode='QUATERNION'
            pb.rotation_quaternion=rel.inverted()@local
        bpy.context.view_layer.update()
        yield frame
    for obj in set(scene.objects)-before: bpy.data.objects.remove(obj,do_unlink=True)


def arm_pose(rig, pose):
    from mathutils import Matrix
    rig.animation_data_clear()
    for bone in rig.pose.bones:
        bone.matrix_basis=Matrix.Identity(4)
    for side, sign in [('Left',-1),('Right',1)]:
        angles = {'raised': [('Arm',(0,1,0),48)],
                  'reach': [('Arm',(0,0,1),68),('ForeArm',(0,0,1),16)],
                  'elbow': [('Arm',(0,1,0),-38),('ForeArm',(0,0,1),85)]}[pose]
        for joint, axis, degrees in angles:
            bone=next(b for b in rig.pose.bones if b.name.split(':')[-1]==side+joint)
            rest=(rig.matrix_world@bone.bone.matrix_local).to_quaternion()
            bone.rotation_mode='QUATERNION'
            bone.rotation_quaternion=rest.inverted()@Quaternion(Vector(axis),sign*np.deg2rad(degrees))@rest
    bpy.context.view_layer.update()


def mask_candidates(body, shirt, body_faces, shirt_faces, interior, height):
    from mathutils.kdtree import KDTree
    edges,counts=np.unique(np.sort(shirt_faces[:,[0,1,1,2,2,0]].reshape(-1,2),axis=1),
                           axis=0,return_counts=True)
    border=shirt[np.unique(edges[counts==1])]
    if not len(border):return np.zeros(len(body_faces),bool)
    boundary=KDTree(len(border))
    for i,p in enumerate(border):boundary.insert(p,i)
    boundary.balance()
    cloth=tree(shirt,shirt_faces)
    tri=body[body_faces]
    normal=np.cross(tri[:,1]-tri[:,0],tri[:,2]-tri[:,0])
    vn=np.zeros_like(body)
    for k in range(3):np.add.at(vn,body_faces[:,k],normal)
    vn/=np.maximum(np.linalg.norm(vn,axis=1)[:,None],1e-12)
    good=np.zeros(len(body),bool)
    for i in np.unique(body_faces[interior]):
        if boundary.find(body[i])[2]<.023*height:continue
        hit,n,_,_=cloth.ray_cast(body[i]-.012*height*vn[i],vn[i],.10*height)
        if hit is not None and abs(np.dot(n,vn[i]))>.22:good[i]=True
    return interior & good[body_faces].all(1)


def main(run,out,mask,only):
    scene=bpy.context.scene
    rig,=[o for o in scene.objects if o.type=='ARMATURE']
    shirt=scene.objects['Linen Shirt'];pants=scene.objects.get('Outfit Trousers')
    body,=[o for o in scene.objects if o.type=='MESH' and o not in (shirt,pants)]
    objects=[body,shirt]+([pants] if pants else [])
    rig.data.pose_position='REST';bpy.context.view_layer.update()
    rest=[opt.world_vertices(o) for o in objects]
    faces=[triangles(o) for o in objects]
    bones={b.name.split(':')[-1]:np.array(rig.matrix_world@b.head_local) for b in rig.data.bones}
    x=bones['LeftArm']-bones['RightArm'];x[2]=0;x/=np.linalg.norm(x)
    mid=(bones['RightArm']+bones['LeftArm'])/2
    h=np.ptp(rest[0][:,2])
    pts=rest[0][faces[0]].mean(1);lateral=(pts-mid)@x
    garment_x=(rest[1]-mid)@x
    # Interior guard bands keep intentionally visible neck, hands and hem out of the score.
    shoulder=abs((bones['LeftArm']-mid)@x)
    torso=(abs(lateral)<shoulder*1.02)&(pts[:,2]>rest[1][:,2].min()+.045*h)&(pts[:,2]<bones['Neck'][2]-.040*h)
    arm=np.zeros(len(pts),bool)
    for side,sign in [('Left',1),('Right',-1)]:
        end=np.max(sign*garment_x)-.035*h
        arm|=(sign*lateral>shoulder*.85)&(sign*lateral<end)&(abs(pts[:,2]-bones[side+'Arm'][2])<.068*h)
    offsets=np.cumsum([0]+[len(p) for p in rest])
    face=np.concatenate([t+offsets[i] for i,t in enumerate(faces)]).astype(np.int32)
    labels=np.concatenate([np.where(torso|arm,4,1),np.full(len(faces[1]),2),
                           np.full(len(faces[2]),3) if pants else np.empty(0)]).astype(np.uint8)
    if mask:
        eligible=mask_candidates(rest[0],rest[1],faces[0],faces[1],torso|arm,h)
        uv=np.array([v.uv[:] for v in body.data.uv_layers.active.data])
        corner_uv=uv[[t.loops[:] for t in body.data.loop_triangles]]
        np.savez(out/'body.npz',eligible=eligible,uv=corner_uv,centres=pts)
    np.savez(out/'topology.npz',faces=face,labels=labels,body_faces=len(faces[0]),height=h,
             center=(rest[0].min(0)+rest[0].max(0))/2)
    edge=edge_ids(faces[1]);el=length(rest[1],edge)
    joint_regions={}
    for label,joint in [('shoulder','Arm'),('elbow','ForeArm')]:
        m=rest[1][edge].mean(1)
        dist=np.minimum.reduce([np.linalg.norm(m-bones[side+joint],axis=1) for side in ('Left','Right')])
        joint_regions[label]=(dist<.064*h)&(el>1e-5*h)
    # Evaluate variation of the upper contour over adjacent upper-arm slices at rest.
    outlines=[]
    for sg in (-1,1):
        levels=np.linspace(.75*shoulder,1.65*shoulder,13)
        sections=[rest[1][abs(sg*garment_x-v)<.009*h,2] for v in levels]
        line=[np.percentile(section,98) for section in sections if len(section)]
        if len(line)>=3:outlines.append(float(np.max(np.abs(np.diff(line,n=2)))*500))
    info={'outline_local_peak_mm':max(outlines, default=None),'states':{}}
    def save(clip,frame):
        key=f'{clip}_{frame:03d}'
        p=[opt.world_vertices(o) for o in objects]
        np.save(out/(key+'.npy'),np.concatenate(p).astype(np.float32))
        info['states'][key]={n:strain(p[1],edge[m],el[m])['p99_abs_pct'] if m.any() else None for n,m in joint_regions.items()}
    if not only:save('rest',0)
    lo,hi=opt.clip_range(rig)
    rig.data.pose_position='POSE'
    if not only:
        for frame in range(round(lo),round(hi)+1):
            scene.frame_set(frame);save('walk',frame)
        if run:
            for frame in running(rig,run):save('run',frame)
    for pose in (('reach','elbow') if only else ('raised','reach','elbow')):
        arm_pose(rig,pose);save(pose,0)
    (out/'poses.json').write_text(json.dumps(info))

if __name__=='__main__':
    args=sys.argv[sys.argv.index('--')+1:]
    scene_file,run,out=map(Path,args[:3])
    bpy.ops.wm.open_mainfile(filepath=str(scene_file.resolve()))
    main(run.resolve(),out,'--mask' in args,'--new-poses-only' in args)
