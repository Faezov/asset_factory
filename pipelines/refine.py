"""Create a new embedded GLB version from a pinned source and refinement settings."""
import argparse
import json
import math
from pathlib import Path
import shutil
import tempfile

from shared.character_glb import Glb
from shared.files import digest


def unassigned_primitives(doc):
    return [p for mesh in doc["meshes"] for p in mesh["primitives"] if "material" not in p]


def material_info(doc):
    materials = doc.get("materials", [])
    if unassigned_primitives(doc):
        materials = [*materials, {"name": "Default material"}]
    return [dict(name=m.get("name") or f"Material {i+1}", **{
        key: m.get("pbrMetallicRoughness", {}).get(key, default)
        for key, default in (("baseColorFactor", [1, 1, 1, 1]), ("roughnessFactor", 1), ("metallicFactor", 1))
    }) for i, m in enumerate(materials)]


def edit_material(model, options):
    mats = model.doc.setdefault("materials", [])
    i = options["material"]
    if i == len(mats):
        primitives = unassigned_primitives(model.doc)
        if primitives:
            mats.append({"name": "Default material"})
            for p in primitives:
                p["material"] = i
    if not 0 <= i < len(mats):
        raise ValueError("Select an existing material")
    pbr = mats[i].setdefault("pbrMetallicRoughness", {})
    if "color" in options:
        mats_alpha = pbr.get("baseColorFactor", [1, 1, 1, 1])[3]
        c = options["color"]
        rgb = [int(c[k:k+2], 16)/255 for k in (1,3,5)]
        pbr["baseColorFactor"] = [v/12.92 if v <= .04045 else ((v+.055)/1.055)**2.4 for v in rgb]
        pbr["baseColorFactor"].append(mats_alpha)
    for name in ("roughness", "metallic"):
        if name in options:
            value = options[name]
            if not math.isfinite(value) or not 0 <= value <= 1:
                raise ValueError("Material factors must be between zero and one")
            pbr[name+"Factor"] = value


def build(source, output, settings):
    if output.exists():
        raise FileExistsError(output)
    model = Glb(source)
    if settings["operation"] == "geometry":
        from pipelines.geometry import reduce_geometry
        reduce_geometry(model, settings["triangles"])
    elif settings["operation"] == "material":
        edit_material(model, settings)
    else:
        raise ValueError("Unknown refinement operation")
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as temp:
        staged = Path(temp) / "model.glb"
        model.save(staged)
        manifest = source.with_suffix(".body.json")
        if settings.get("preserve_mask"):
            variant = source.with_suffix(".body.glb")
            hashes = json.loads(manifest.read_text())
            if hashes["shirt_sha256"] != digest(source) or hashes["variant_sha256"] != digest(variant):
                raise ValueError("The source mask files have changed")
            shutil.copyfile(variant, staged.with_suffix(".body.glb"))
            hashes["shirt_sha256"] = digest(staged)
            staged.with_suffix(".body.json").write_text(json.dumps(hashes, indent=2))
            for suffix in (".body.glb", ".body.json"):
                path = output.with_suffix(suffix)
                # An interrupted run may already have published one matching sidecar.
                if path.exists() and digest(path) == digest(staged.with_suffix(suffix)):
                    continue
                path.hardlink_to(staged.with_suffix(suffix))
        # A final filename is recoverable by the existing queue after interruption.
        output.hardlink_to(staged)
    print(f"Saved: {output}", flush=True)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("source", type=Path)
    cli.add_argument("output", type=Path)
    cli.add_argument("--settings", type=json.loads, required=True)
    args = cli.parse_args()
    build(args.source, args.output, args.settings)
