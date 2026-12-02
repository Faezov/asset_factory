"""Render the actual material graphs with the same orthographic studio lighting."""
import argparse
import math
import sys
from pathlib import Path

import bpy
import numpy as np
from mathutils import Vector


def setup(scene):
    scene.render.engine = 'CYCLES'
    scene.cycles.samples = 12
    scene.cycles.use_denoising = True
    prefs = bpy.context.preferences.addons['cycles'].preferences
    try:
        prefs.compute_device_type = 'OPTIX'
        prefs.refresh_devices()
        cards = [d for d in prefs.devices if d.type == 'OPTIX']
        for d in prefs.devices:
            d.use = d in cards
        if cards:
            scene.cycles.device = 'GPU'
    except (TypeError, RuntimeError):
        pass
    scene.render.resolution_x = 560
    scene.render.resolution_y = 600
    scene.render.resolution_percentage = 100
    scene.render.film_transparent = False
    scene.world = bpy.data.worlds.new('Review studio')
    scene.world.color = (.28, .28, .28)
    scene.view_settings.view_transform = 'AgX'
    scene.view_settings.look = 'AgX - Medium High Contrast'
    scene.render.image_settings.file_format = 'PNG'
    scene.render.image_settings.color_mode = 'RGB'


def draw(garment, directory, views, source=False):
    scene = bpy.context.scene
    mesh = garment.evaluated_get(bpy.context.evaluated_depsgraph_get())
    pos = np.empty(len(mesh.data.vertices)*3,np.float32)
    mesh.data.vertices.foreach_get('co',pos)
    m = np.asarray(mesh.matrix_world)
    pos = pos.reshape(-1,3)@m[:3,:3].T+m[:3,3]
    low, high = pos.min(0), pos.max(0)
    center = Vector((low+high)/2)
    size = float(high[2]-low[2])
    if not source:
        # Same framing for all character fits.
        size = .565 * float(bpy.context.scene.objects['Human'].dimensions.z)
        neck = next(b for b in garment.parent.pose.bones if b.name.endswith(':Neck') or b.name=='Neck')
        center = garment.parent.matrix_world @ neck.head
        center.z -= size * .22
    camdata = bpy.data.cameras.new('Review')
    cam = bpy.data.objects.new('Review',camdata)
    scene.collection.objects.link(cam)
    scene.camera = cam
    camdata.type = 'ORTHO'
    camdata.ortho_scale = size * (1.22 if source else 1.)
    lamps = []
    for side, front, up, power, width in [(-1.5,2.,2.5,145,1.7),(1.7,1.,.7,80,1.8),(.6,-1.5,1.7,140,1.3)]:
        data = bpy.data.lights.new('Softbox','AREA')
        data.energy = power * size**2
        data.shape = 'DISK'
        data.size = width*size
        ob = bpy.data.objects.new('Softbox',data)
        scene.collection.objects.link(ob)
        lamps.append((ob,side,front,up))
    directory.mkdir(parents=True,exist_ok=True)
    for name, azimuth, elevation in views:
        a = math.radians(azimuth)
        front = Vector((math.sin(a),-math.cos(a),0))
        right = Vector((math.cos(a),math.sin(a),0))
        z = Vector((0,0,1))
        cam.location = center + (front+z*math.tan(math.radians(elevation)))*size*3
        cam.rotation_euler = (center-cam.location).to_track_quat('-Z','Y').to_euler()
        for ob,s,f,u in lamps:
            ob.location = center + (right*s+front*f+z*u)*size
            ob.rotation_euler=(center-ob.location).to_track_quat('-Z','Y').to_euler()
        scene.render.filepath=str(directory/(name+'.png'))
        bpy.ops.render.render(write_still=True)
    for ob in [cam]+[lamp[0] for lamp in lamps]:
        bpy.data.objects.remove(ob,do_unlink=True)


VIEWS = [('front',0,0),('side',90,0),('back',180,0),('three_quarter',35,7)]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('label')
    parser.add_argument('--source',type=Path)
    parser.add_argument('--clips',action='store_true')
    a = parser.parse_args(sys.argv[sys.argv.index('--')+1:])
    out = Path(__file__).resolve().parent/a.label
    if a.source:
        bpy.ops.wm.read_factory_settings(use_empty=True)
        bpy.ops.import_scene.gltf(filepath=str(a.source.resolve()))
        armor = next(o for o in bpy.context.scene.objects if o.type=='MESH')
    else:
        armor = next(o for o in bpy.context.scene.objects if o.type=='MESH' and o.name!='Human')
        rig = bpy.context.scene.objects['Human.rig']
        rig.data.pose_position='REST'
        bpy.context.view_layer.update()
    setup(bpy.context.scene)
    draw(armor,out,VIEWS,bool(a.source))
    if a.clips:
        rig.data.pose_position='POSE'
        for name in ['idle','walking','running']:
            act=bpy.data.actions[name]
            rig.animation_data.action=act
            rig.animation_data.action_slot=act.slots[0]
            lo,hi=act.frame_range
            bpy.context.scene.frame_set(round(lo+.28*(hi-lo)))
            draw(armor,out/name,VIEWS)

if __name__=='__main__':
    main()
