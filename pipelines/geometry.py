"""Reduce triangles on original GLB vertices using the local meshoptimizer library."""
from collections import Counter
import ctypes as ct
from ctypes.util import find_library
import os

import numpy as np


def simplifier():
    library = os.environ.get("ASSET_FACTORY_MESHOPT") or find_library("meshoptimizer")
    if not library:
        library = "/snap/blender/current/lib/libmeshoptimizer.so"
    try:
        fn = ct.CDLL(library).meshopt_simplify
    except (OSError, AttributeError) as exc:
        raise ValueError("Install libmeshoptimizer or set ASSET_FACTORY_MESHOPT to its shared library") from exc
    uints = np.ctypeslib.ndpointer(dtype=np.uint32, ndim=1, flags="C_CONTIGUOUS")
    floats = np.ctypeslib.ndpointer(dtype=np.float32, ndim=2, flags="C_CONTIGUOUS")
    fn.argtypes = [uints, uints, ct.c_size_t, floats, ct.c_size_t, ct.c_size_t,
                   ct.c_size_t, ct.c_float, ct.c_uint, ct.POINTER(ct.c_float)]
    fn.restype = ct.c_size_t
    return fn


def reduce_geometry(model, budget):
    doc = model.doc
    if any("assetFactoryBodyIndices" in m.get("extras", {}) for m in doc["meshes"]):
        raise ValueError("Optimize the individual parts of a reversibly masked outfit")
    if any(not e.startswith("KHR_materials_") and e != "KHR_texture_transform" for e in doc.get("extensionsUsed", [])):
        raise ValueError("Geometry optimization requires uncompressed core glTF geometry")
    primitives = [p for mesh in doc["meshes"] for p in mesh["primitives"]]
    accessors = doc["accessors"]
    if any(p.get("mode", 4) != 4 or p.get("extensions") for p in primitives):
        raise ValueError("Geometry optimization requires triangle primitives")
    if any("sparse" in a for a in accessors):
        raise ValueError("Sparse accessors are not supported for geometry optimization")

    def streams(prim):
        return [i for attrs in [prim["attributes"], *prim.get("targets", [])] for i in attrs.values()]

    counts = [accessors[p.get("indices", p["attributes"]["POSITION"])]["count"] for p in primitives]
    before = sum(counts) // 3
    if not len(primitives) <= budget < before:
        raise ValueError(f"Choose a budget from {len(primitives)} to {before - 1} triangles")
    uses = Counter(i for p in primitives for i in streams(p))
    uses.update(p["indices"] for p in primitives if "indices" in p)
    uses.update(s["inverseBindMatrices"] for s in doc.get("skins", []) if "inverseBindMatrices" in s)
    uses.update(s[k] for a in doc.get("animations", []) for s in a["samplers"] for k in ("input","output"))
    views = Counter(a["bufferView"] for a in accessors)
    views.update(i["bufferView"] for i in doc.get("images", []) if "bufferView" in i)
    replacements = {}

    def private_stream(i):
        return uses[i] == 1 and views[accessors[i]["bufferView"]] == 1

    def replace(i, values):
        a = accessors[i]
        view = a["bufferView"]
        replacements[view] = values.tobytes()
        a.pop("byteOffset", None)
        doc["bufferViews"][view].pop("byteStride", None)
        a["count"] = len(values)
        for name, reducer in (("min", np.min), ("max", np.max)):
            if name in a:
                a[name] = reducer(values.reshape(len(values), -1), axis=0).tolist()

    fn = simplifier()
    actual = 0
    for p, count in zip(primitives, counts):
        pos_id = p["attributes"]["POSITION"]
        pos = np.ascontiguousarray(model.arr(pos_id), dtype=np.float32)
        index_id = p.get("indices")
        if index_id is None:
            indices = np.arange(len(pos), dtype=np.uint32)
        else:
            a = accessors[index_id]
            if a["type"] != "SCALAR" or a["componentType"] not in (5121,5123,5125):
                raise ValueError("Invalid triangle indices")
            indices = np.ascontiguousarray(model.arr(index_id).ravel(), dtype=np.uint32)
        if (len(indices) != count or count < 3 or count % 3 or pos.shape[1] != 3 or not len(pos)
                or not np.isfinite(pos).all() or int(indices.max()) >= len(pos)):
            raise ValueError("Invalid triangle primitive")
        target = 3 * max(1, round(count / 3 * budget / before))
        dest = np.empty_like(indices)
        length = fn(dest, indices, count, pos, len(pos), pos.strides[0], min(target,count), 1.0, 0, None)
        if length < 3 or length > count or length % 3:
            raise ValueError("Simplification would remove an entire material primitive")
        indices = dest[:length]
        actual += length // 3
        arrays = streams(p)
        if all(private_stream(i) for i in arrays):
            used, remapped = np.unique(indices, return_inverse=True)
            for i in arrays:
                values = model.arr(i)
                if len(values) != len(pos):
                    raise ValueError("Mismatched primitive vertex counts")
                replace(i, values[used])
            indices = remapped
        # Keep shared accessors available to their other users.
        if index_id is None or not private_stream(index_id):
            view = len(doc["bufferViews"])
            doc["bufferViews"].append({"buffer":0,"target":34963})
            index_id = len(accessors)
            accessors.append({"bufferView":view,"type":"SCALAR"})
            p["indices"] = index_id
        small = int(indices.max()) < 65535
        accessors[index_id]["componentType"] = 5123 if small else 5125
        replace(index_id, indices.astype("<u2" if small else "<u4"))

    if actual >= before:
        raise ValueError("The mesh could not be reduced with its existing topology")
    packed = bytearray()
    for i, view in enumerate(doc["bufferViews"]):
        data = replacements[i] if i in replacements else model.view(i)
        packed.extend(bytes(-len(packed) % 4))
        view.update(byteOffset=len(packed), byteLength=len(data))
        packed.extend(data)
    model.binary = bytes(packed)
    print(f"Triangles: {before:,} -> {actual:,} (target {budget:,})", flush=True)
