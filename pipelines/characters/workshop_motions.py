"""Bake compatible FBXs into small, character-specific Workshop clips using Blender's CPU."""
import array
from pathlib import Path
import sys

import bpy
from mathutils import Matrix, Quaternion
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from config.paths import workspace_path
from pipelines.equipment.equipment_builder.capture_shirt import running
from shared.character_glb import Glb
from shared.rigs import rig_document, skeleton_id


def bake(character, motion, destination):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=str(character), disable_bone_shape=True)
    rig, = (o for o in bpy.context.scene.objects if o.type == 'ARMATURE')
    model = Glb(character)
    nodes = model.doc['nodes']
    parents = {c: i for i, n in enumerate(nodes) for c in n.get('children', [])}

    def rest(i):
        n = nodes[i]
        q = (Matrix([n['matrix'][s:s+4] for s in range(0, 16, 4)]).transposed().to_quaternion()
             if 'matrix' in n else Quaternion([n.get('rotation', [0,0,0,1])[k] for k in (3,0,1,2)]))
        return rest(parents[i]) @ q if i in parents else q

    joints = model.doc['skins'][0]['joints']
    basis = Quaternion((1, 0, 0), -1.5707963267948966)
    world = {i: rest(i) for i in range(len(nodes))}
    values = {i: [] for i in joints}
    last = {}
    times = []
    scene = bpy.context.scene
    for frame in running(rig, motion):
        times.append(frame * scene.render.fps_base / scene.render.fps)
        pose = {}
        for i in joints:
            pb = rig.pose.bones[nodes[i]['name']]
            axis = basis @ rig.matrix_world.to_quaternion()
            delta = axis @ pb.matrix.to_quaternion() @ pb.bone.matrix_local.to_quaternion().inverted() @ axis.inverted()
            pose[i] = delta @ world[i]
        for i in joints:
            p = parents.get(i)
            parent = pose.get(p, world.get(p, Quaternion()))
            q = (parent.inverted() @ pose[i]).normalized()
            if i in last:
                q.make_compatible(last[i])
            last[i] = q
            values[i].extend((q.x, q.y, q.z, q.w))
    if len(times) < 2:
        raise ValueError('Motion contains fewer than two frames')
    animation = {'name': motion.stem.replace('_',' ').title(), 'channels': [], 'samplers': []}
    rig_key = skeleton_id(model.doc)
    model.doc = {'asset': {'version':'2.0'}, 'extras': {'assetFactoryRig':rig_key}, 'nodes':[{'name':nodes[i]['name']} for i in joints],
                 'animations':[animation], 'buffers':[{}], 'bufferViews':[], 'accessors':[]}
    model.binary = b''
    def accessor(data, width, kind, **kwargs):
        view = model.append_view(array.array('f', data).tobytes())
        model.doc['accessors'].append(dict(bufferView=view, componentType=5126, type=kind, count=len(data)//width, **kwargs))
        return len(model.doc['accessors']) - 1
    clock = accessor([t-times[0] for t in times], 1, 'SCALAR', min=[0], max=[times[-1]-times[0]])
    for j, i in enumerate(joints):
        animation['samplers'].append({'input':clock, 'output':accessor(values[i], 4, 'VEC4')})
        animation['channels'].append({'sampler':j, 'target':{'node':j, 'path':'rotation'}})
    destination.mkdir(parents=True, exist_ok=True)
    target = destination / (motion.stem + '.glb')
    model.save(target)
    print(f'Saved {len(times)} in-place frames to {target}', flush=True)


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("character",type=Path)
    parser.add_argument("motions",nargs="+",type=Path)
    parser.add_argument("--output-dir",type=Path)
    args = parser.parse_args(sys.argv[sys.argv.index("--")+1:])
    character, motions = args.character.resolve(), [p.resolve() for p in args.motions]
    dest = args.output_dir or workspace_path() / 'animations/rigs' / skeleton_id(rig_document(character))
    for motion in motions:
        bake(character, motion, dest)
