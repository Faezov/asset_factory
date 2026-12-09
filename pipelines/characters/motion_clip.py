"""Extract a named range of skeletal animation into an independent embedded GLB."""

import math
from copy import copy

import numpy as np

from shared.character_glb import Glb


def duration(model, index):
    samplers = model.doc["animations"][index]["samplers"]
    return max(float(model.arr(s["input"])[-1, 0]) for s in samplers)


def sample(times, values, t, step, rotation):
    i = np.searchsorted(times, t, side="right") - 1
    if i < 0:
        return values[0]
    if i >= len(times) - 1 or step:
        return values[i]
    f = (t - times[i]) / (times[i + 1] - times[i])
    a, b = values[i], values[i + 1]
    if rotation:
        dot = np.dot(a, b)
        if dot < 0:
            b, dot = -b, -dot
        if dot < 0.9995:
            angle = math.acos(np.clip(dot, -1, 1))
            return (math.sin((1 - f) * angle) * a + math.sin(f * angle) * b) / math.sin(
                angle
            )
        q = a * (1 - f) + b * f
        return q / np.linalg.norm(q)
    return a * (1 - f) + b * f


def extract(source, index, output, name, start, end, loop, rig):
    model = Glb(source)
    if not 0 <= index < len(model.doc.get("animations", [])):
        raise ValueError("The selected source clip is unavailable")
    total = duration(model, index)
    end = total if end is None else end
    if not 0 <= start < end <= total + 1e-6:
        raise ValueError(f"Choose a trim range within 0–{total:.4f} seconds")
    end = min(end, total)
    if start >= end:
        raise ValueError("The trim range must include part of the clip")
    original = model.doc["animations"][index]
    result = copy(model)
    clip = {"name": name, "channels": [], "samplers": [], "extras": {"loop": loop}}
    result.doc = {
        "asset": {"version": "2.0"},
        "extras": {"assetFactoryRig": rig},
        "buffers": [{}],
        "bufferViews": [],
        "accessors": [],
        "nodes": [],
        "animations": [clip],
    }
    result.binary = b""

    def accessor(values, kind):
        arr = np.asarray(values, dtype="<f4")
        item = {
            "bufferView": result.append_view(arr.tobytes()),
            "componentType": 5126,
            "count": len(arr),
            "type": kind,
        }
        if kind == "SCALAR":
            item.update(min=[float(arr[0])], max=[float(arr[-1])])
        result.doc["accessors"].append(item)
        return len(result.doc["accessors"]) - 1

    nodes, clocks = {}, {}
    for ch in original["channels"]:
        target = ch["target"]
        path = target["path"]
        if path not in ("rotation", "translation", "scale"):
            raise ValueError(
                "Only skeletal rotation, translation and scale tracks can be trimmed"
            )
        s = original["samplers"][ch["sampler"]]
        interp = s.get("interpolation", "LINEAR")
        if interp not in ("LINEAR", "STEP"):
            raise ValueError(f"Unsupported animation interpolation: {interp}")
        n = target["node"]
        if n not in nodes:
            nodes[n] = len(nodes)
            result.doc["nodes"].append({"name": model.doc["nodes"][n]["name"]})
        t = model.arr(s["input"]).ravel().astype(float)
        descriptor = model.doc["accessors"][s["output"]]
        if "sparse" in descriptor or "sparse" in model.doc["accessors"][s["input"]]:
            raise ValueError("Sparse animation tracks are unsupported")
        v = model.arr(s["output"])
        if descriptor.get("normalized") and v.dtype.kind in "iu":
            v = np.maximum(v.astype(float) / np.iinfo(v.dtype).max, -1)
        rot = path == "rotation"
        if rot and not np.allclose(np.linalg.norm(v, axis=1), 1, atol=0.002):
            raise ValueError("Invalid rotation keyframe")
        if (
            len(t) != len(v)
            or not len(t)
            or v.shape[1] != (4 if rot else 3)
            or not np.isfinite(t).all()
            or not np.isfinite(v).all()
            or np.any(np.diff(t) <= 0)
        ):
            raise ValueError("Invalid animation sampler")
        shifted = (t - start).astype("<f4")
        inside = (shifted > 0) & (shifted < np.float32(end - start))
        if s["input"] not in clocks:
            clock = np.r_[0, shifted[inside], end - start].astype("<f4")
            if np.any(np.diff(clock) <= 0):
                raise ValueError("Trim boundary is too close to a keyframe")
            clocks[s["input"]] = accessor(clock, "SCALAR")
        keys = np.vstack(
            [
                sample(t, v, start, interp == "STEP", rot),
                v[inside],
                sample(t, v, end, interp == "STEP", rot),
            ]
        )
        clip["channels"].append(
            {
                "sampler": len(clip["samplers"]),
                "target": {"node": nodes[n], "path": path},
            }
        )
        clip["samplers"].append(
            {
                "input": clocks[s["input"]],
                "output": accessor(keys, "VEC4" if rot else "VEC3"),
                "interpolation": interp,
            }
        )
    result.save(output)
