"""Render the worst measured contact frame in each clip from all four cameras."""
import json
import sys
from pathlib import Path
import bpy
sys.path.insert(0,str(Path(__file__).resolve().parent))
from render_views import draw,setup,VIEWS

root=Path(__file__).resolve().parent
tag=sys.argv[sys.argv.index('--')+1]
r=json.loads((root/tag/'metrics.json').read_text())
rig=bpy.data.objects['Human.rig']
armor=bpy.data.objects['Equipment.LeatherArmor']
rig.data.pose_position='POSE'
setup(bpy.context.scene)
for clip,frames in r['frames'].items():
    action=bpy.data.actions[clip]
    rig.animation_data.action=action
    rig.animation_data.action_slot=action.slots[0]
    worst=max(frames,key=lambda f:frames[f]['inside_1mm_pct'])
    bpy.context.scene.frame_set(int(worst))
    draw(armor,root/tag/('worst_'+clip+'_'+worst),VIEWS)
