"""Check whether the animated arms intersect the canonical flanks without equipment."""
import json
import sys
from pathlib import Path
import bpy
import numpy as np
sys.path.insert(0,str(Path(__file__).resolve().parent))
from measure import geometry,tree

body=bpy.data.objects['Human']
rig=bpy.data.objects['Human.rig']
rig.data.pose_position='REST'
bpy.context.view_layer.update()
p,t=geometry(body)
mid=p[t].mean(1)
# Separate mid-upper-arm/forearm faces from trunk faces by their T-pose locations.
# This excludes their shared anatomical joint and its immediate neighbours.
arm=(np.abs(mid[:,0])>.27)&(mid[:,2]>1.22)
trunk=(np.abs(mid[:,0])<.183)&(mid[:,2]>.96)&(mid[:,2]<1.31)
rig.data.pose_position='POSE'
report={}
for name in ['idle','walking','running']:
    a=bpy.data.actions[name]
    rig.animation_data.action=a
    rig.animation_data.action_slot=a.slots[0]
    count={}
    for f in range(int(a.frame_range[0]),int(a.frame_range[1])+1):
        bpy.context.scene.frame_set(f)
        pos,_=geometry(body)
        hits=tree(pos,t[arm]).overlap(tree(pos,t[trunk]))
        if hits: count[str(f)]=len(hits)
    report[name]=count
Path(__file__).with_name('canonical_arm_contact.json').write_text(json.dumps(report,indent=2))
print({k:len(v) for k,v in report.items()})
