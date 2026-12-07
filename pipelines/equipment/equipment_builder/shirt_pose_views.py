"""Matched textured views of a scratch outfit at a running pose and three arm poses."""
import json
from pathlib import Path
import sys
import bpy

sys.path.insert(0,str(Path(__file__).resolve().parents[3]))
from pipelines.equipment.equipment_builder.capture_shirt import arm_pose,running
from pipelines.equipment.equipment_builder.common import draw


def render(scene_path,motion,review,output):
    bpy.ops.wm.open_mainfile(filepath=str(scene_path))
    scene=bpy.context.scene
    rig,=[o for o in scene.objects if o.type=='ARMATURE']
    body,=[o for o in scene.objects if o.type=='MESH' and o.name not in ('Linen Shirt','Outfit Trousers')]
    rig.data.pose_position='POSE'
    states=json.loads(review.read_text())['frames']
    frames=sorted(int(k.split('_')[1]) for k in states if k.startswith('run_'))
    target=frames[len(frames)//3]
    outfit=set(scene.objects)
    for frame in running(rig,motion):
        if frame==target:
            for donor in set(scene.objects)-outfit:
                donor.hide_render=True
            draw(output,[body],'run',[('quarter',32),('side',90)])
    for pose in ('raised','reach','elbow'):
        arm_pose(rig,pose);draw(output,[body],pose,[('quarter',32)])
    (output/'textured_poses.json').write_text(json.dumps(dict(running_frame=target,arm_poses=['raised','reach','elbow']),indent=2)+'\n')


if __name__=='__main__':render(*map(Path,sys.argv[sys.argv.index('--')+1:]))
