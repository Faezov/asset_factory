"""Run inside Blender on the two outfits produced by verify.py."""
import json
from pathlib import Path
import sys

import bpy
import numpy as np


def capture(path):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    scene.render.fps = 30
    bpy.ops.import_scene.gltf(filepath=str(path), disable_bone_shape=True)
    rig, = (o for o in scene.objects if o.type == "ARMATURE")
    action, = bpy.data.actions
    for track in rig.animation_data.nla_tracks:
        track.mute = True
    rig.animation_data.action = action
    rig.animation_data.action_slot = action.slots[0]
    frames = range(round(action.frame_range[0]), round(action.frame_range[1]) + 1)
    assert len(rig.data.bones) == 22 and len(frames) == 32
    meshes = {o.get("equipmentSlot", "character"):o for o in scene.objects if o.type == "MESH"}
    assert set(meshes) == {"character", "torso", "legs"}
    records = {}
    for slot, obj in meshes.items():
        assert obj.find_armature() == rig
        # Vertices at seams can share positions. Include named skin weights so a
        # coincident point bound differently cannot pass a deformation comparison.
        keys = [(tuple(v.co), tuple(sorted((obj.vertex_groups[g.group].name,g.weight)
                                          for g in v.groups if g.weight))) for v in obj.data.vertices]
        records[slot] = (keys, [])
    for frame in frames:
        scene.frame_set(frame)
        graph = bpy.context.evaluated_depsgraph_get()
        for slot, obj in meshes.items():
            evaluated = obj.evaluated_get(graph)
            xyz = np.empty((len(evaluated.data.vertices),3),dtype=np.float32)
            evaluated.data.vertices.foreach_get("co",xyz.ravel())
            mat = np.asarray(evaluated.matrix_world)
            world = xyz @ mat[:3,:3].T + mat[:3,3]
            assert np.isfinite(world).all()
            records[slot][1].append(world)
    return records, list(frames)


root = Path(sys.argv[sys.argv.index("--")+1]).resolve()
before, frames = capture(root / "reference.glb")
after, actual_frames = capture(root / "optimized.glb")
assert frames == actual_frames
results = dict(blender=bpy.app.version_string, frames=frames, meshes={})
for slot, (keys, coords) in after.items():
    original, poses = before[slot]
    lookup = {k:i for i,k in enumerate(original)}
    keep = [lookup[k] for k in keys]
    error = max(float(np.linalg.norm(a-b[keep],axis=1).max()) for a,b in zip(coords,poses))
    travel = max(float(np.linalg.norm(a-coords[0],axis=1).max()) for a in coords)
    assert error < 1e-5 and travel > .01, (slot, error, travel)
    results["meshes"][slot] = dict(vertices=len(keys), max_animated_difference_m=error,
                                  max_motion_from_first_frame_m=travel)
(root / "walk.json").write_text(json.dumps(results,indent=2)+"\n")
print("WALK VERIFIED", json.dumps(results))
