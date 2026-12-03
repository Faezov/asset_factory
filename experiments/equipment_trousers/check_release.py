"""Verify the package-only change against the saved outfit and a fresh Blender scene."""
import json
from pathlib import Path
import sys
import bpy

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]
sys.path.insert(0,str(ROOT))
from equipment_builder.common import attach,load,opt,triangles
from equipment_builder.review import inventory
from procedural_vest.review import nearest_error


def pose(rig,ob,frame):
    rig.data.pose_position='REST' if frame=='rest' else 'POSE'
    if frame!='rest':bpy.context.scene.frame_set(frame)
    bpy.context.view_layer.update()
    return opt.world_vertices(ob)


def main():
    package=Path(sys.argv[-1]).resolve()
    char=ROOT/'characters/human_male/bald_guy_walking.glb'
    frames=['rest',0,8,16,23,31]
    bpy.ops.wm.open_mainfile(filepath=str(HERE/'direct_bb5eb43ebe2f/dressed_character.blend'))
    scene=bpy.context.scene
    rig,=[o for o in scene.objects if o.type=='ARMATURE']
    trousers=scene.objects['Medieval Trousers']
    meshes=[o for o in scene.objects if o.type=='MESH']
    assert len(meshes)==3 and all(o.modifiers[0].object==rig for o in meshes)
    reference=[pose(rig,trousers,f) for f in frames]
    idx=inventory(package)
    assert idx==inventory(char)
    load(package,True);rig,ob=opt.get_character()
    def check(rig,ob):
        errors=[]
        for i,f in enumerate(frames):
            points=pose(rig,ob,f)
            errors.append(max(nearest_error(reference[i],points),nearest_error(points,reference[i])))
        return max(errors)
    standalone=check(rig,ob)
    load(char,True);rig,body=opt.get_character()
    ob=attach(package,rig);attached=check(rig,ob)
    assert max(standalone,attached)<1e-4
    report=dict(inventory=idx,rest_and_pose_frames=frames,standalone_max_error_m=standalone,
                canonical_attachment_max_error_m=attached,triangles=len(triangles(ob)),
                dressed_scene_mesh_count=3,dressed_scene_armature_count=1)
    (HERE/'release_blender.json').write_text(json.dumps(report,indent=2)+'\n')
    print(report)

if __name__=='__main__':main()
