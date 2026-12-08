"""Check Studio optimization on local copies of the walking male and green trousers."""
import argparse
import json
from pathlib import Path
from shutil import copyfile

import numpy as np

from shared.assets import glb_info
from shared.character_glb import Glb
from shared.files import digest
from studio.catalog import Catalog
from studio.refinement import GeometryEdit, router as refinement
from studio.worker import generate
from studio.workshop import Outfit, inventory, resolve, router as workshop


def audit(source, result):
    a, b = Glb(source), Glb(result)
    for key in ("skins", "nodes", "animations", "materials", "textures", "images"):
        assert a.doc[key] == b.doc[key], key
    def payload(model, index):
        return model.view(model.doc["accessors"][index]["bufferView"])
    for skin in a.doc["skins"]:
        index = skin["inverseBindMatrices"]
        assert payload(a,index) == payload(b,index)
    for clip in a.doc["animations"]:
        for sampler in clip["samplers"]:
            for key in ("input","output"):
                index = sampler[key]
                assert payload(a,index) == payload(b,index)
    for image in a.doc["images"]:
        index = image["bufferView"]
        assert a.view(index) == b.view(index)
    assert len(b.doc["meshes"]) == len(b.doc["skins"]) == 1
    joints = len(b.doc["skins"][0]["joints"])
    influences = 0
    max_weight_error = 0.
    for prim in b.doc["meshes"][0]["primitives"]:
        attr = prim["attributes"]
        ids, weights = b.arr(attr["JOINTS_0"]), b.arr(attr["WEIGHTS_0"])
        assert ids.max() < joints and np.all(weights >= 0) and "WEIGHTS_1" not in attr
        influences = max(influences, int((weights > 0).sum(axis=1).max()))
        max_weight_error = max(max_weight_error, float(np.abs(weights.sum(axis=1)-1).max()))
    assert influences <= 4 and max_weight_error < 1e-5
    return dict(source_sha256=digest(source), optimized_sha256=digest(result),
                source_triangles=glb_info(source)["triangles"], optimized_triangles=glb_info(result)["triangles"],
                joints=joints, max_influences=influences, max_weight_sum_error=max_weight_error)


def run(source, destination):
    destination.mkdir(parents=True, exist_ok=False)
    c = Catalog(destination)
    c.init()
    for relative in ("characters/human_male/bald_guy_walking.glb", "equipment/green_trousers/green_trousers.glb",
                     "equipment/leather_vest/leather_vest.glb"):
        target = c.root / relative
        target.parent.mkdir(parents=True)
        copyfile(source / relative, target)
    c.scan()
    originals = {v["slot"]: k for k,v in inventory(c).items()}
    slots = dict(originals)
    versions = {v["id"]:v for a in c.assets() for v in a["versions"]}
    optimize = next(r.endpoint for r in refinement(c).routes if r.path.endswith("/geometry"))
    export = next(r.endpoint for r in workshop(c).routes if r.path.endswith("/model"))
    def outfit(name, parts):
        response = export(Outfit(**parts))
        try:
            copyfile(response.path, c.root / name)
        finally:
            response.background.func()
    outfit("reference.glb", originals)
    results = {}
    with (c.home / "worker.lock").open("a") as lock:
        for slot in ("legs", "character"):
            version = versions[slots[slot]]
            original = c.file(version["path"])
            job = optimize(version["id"], GeometryEdit(stamp=version["stamp"], triangles=version["triangles"]//2))
            generate(c, c.job(job["id"]), lock)
            slots[slot] = job["id"]
            resolved, _, _, _ = resolve(c, Outfit(**slots))
            assert resolved[slot]["id"] == job["id"]
            results[slot] = audit(original, resolved[slot]["path"])
    outfit("optimized.glb", slots)
    (c.root / "geometry.json").write_text(json.dumps(results, indent=2) + "\n")
    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="Character Workshop fixture")
    parser.add_argument("destination", type=Path, help="New isolated library")
    args = parser.parse_args()
    run(args.source, args.destination)
