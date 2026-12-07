"""Matched Cycles lighting and camera for character and equipment reviews."""
import bpy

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
