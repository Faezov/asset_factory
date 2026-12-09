"""Verify the saved three-clip Animation Workshop sample by evaluating it in Blender."""

from pathlib import Path
import sys

import bpy
import numpy as np

path = Path(sys.argv[sys.argv.index("--") + 1]).resolve()
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.context.scene.render.fps = 30
bpy.ops.import_scene.gltf(filepath=str(path), disable_bone_shape=True)
(rig,) = (obj for obj in bpy.context.scene.objects if obj.type == "ARMATURE")
(mesh,) = (obj for obj in bpy.context.scene.objects if obj.type == "MESH")
assert mesh.find_armature() == rig and len(rig.data.bones) == 22
assert {action.name for action in bpy.data.actions} == {
    "Walking",
    "Idle",
    "Running cycle",
}


def positions(frame):
    bpy.context.scene.frame_set(frame)
    evaluated = mesh.evaluated_get(bpy.context.evaluated_depsgraph_get())
    xyz = np.empty((len(evaluated.data.vertices), 3), dtype=np.float32)
    evaluated.data.vertices.foreach_get("co", xyz.ravel())
    transform = np.asarray(evaluated.matrix_world)
    return xyz @ transform[:3, :3].T + transform[:3, 3]


for track in rig.animation_data.nla_tracks:
    track.mute = True
for action in bpy.data.actions:
    rig.animation_data.action = action
    rig.animation_data.action_slot = action.slots[0]
    start, end = action.frame_range
    origin = positions(round(start))
    movement = max(
        float(np.linalg.norm(positions(round(t)) - origin, axis=1).max())
        for t in np.linspace(start, end, 5)
    )
    assert np.isfinite(movement) and movement > 0.001
    print(
        action.name,
        round((end - start) / 30, 4),
        "seconds;",
        round(movement, 4),
        "m displacement",
    )
