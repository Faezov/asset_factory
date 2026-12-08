"""Rebuild an opaque torso mask from the exact equipped meshes in a scratch folder."""
import json
from pathlib import Path
import sys


def capture(folder):
    import bpy
    from pipelines.equipment.equipment_builder import capture_shirt
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.context.scene.render.fps = 30
    bpy.ops.import_scene.gltf(filepath=str(folder / "outfit.glb"), disable_bone_shape=True, merge_vertices=True)
    shirt, = [o for o in bpy.context.scene.objects if o.type == "MESH" and o.get("equipmentSlot") == "torso"]
    shirt.name = "Linen Shirt"  # Existing capture worker's scene convention.
    capture_shirt.main(None, folder, True, False)


def rebuild(body, shirt, folder):
    import subprocess
    import numpy as np
    from pipelines.characters.outfit import assemble
    from pipelines.equipment.equipment_builder.body_variant import opaque, variant
    from pipelines.equipment.equipment_builder.visibility import select_mask
    from shared.assets import glb_document
    materials = glb_document(shirt).get("materials", [])
    if not all(opaque(m) for m in materials):
        raise ValueError("Body masking requires an opaque torso material")
    assemble(body, {"torso":shirt}).save(folder / "outfit.glb")
    subprocess.run(["blender","-b","--factory-startup","--disable-autoexec","--python-exit-code","1","-P",
                    Path(__file__).resolve(),"--",folder], check=True)
    with np.load(folder / "topology.npz") as topology:
        states = json.loads((folder / "poses.json").read_text())["states"]
        hidden, stats = select_mask(folder, topology, states, 384)
    if not hidden.any():
        raise ValueError("No body faces could be safely masked for this pair")
    with np.load(folder / "body.npz") as data:
        np.savez(folder / "mapping.npz", hide=hidden, uv=data["uv"])
    result = folder / "result"
    result.mkdir()
    variant(body, shirt, folder / "mapping.npz", result / "body.glb", result / "body.json")
    manifest = result / "body.json"
    manifest.write_text(json.dumps(json.loads(manifest.read_text()) | {"coverage":stats,"poses":list(states)}, indent=2))


if __name__ == "__main__":
    if "--" in sys.argv:
        sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
        capture(Path(sys.argv[-1]))
    else:
        rebuild(*map(Path, sys.argv[1:]))
