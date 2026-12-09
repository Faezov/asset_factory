"""Assemble embedded glTF parts on the character's joint nodes without re-exporting their geometry."""
import math
from shared.character_glb import Glb


def skin_node(doc):
    parts = [(i, n) for i, n in enumerate(doc["nodes"]) if "mesh" in n]
    if len(parts) != 1 or "skin" not in parts[0][1]:
        raise ValueError("Workshop requires one skinned mesh node per input GLB")
    return parts[0]


def joint_map(doc, skin):
    joints = {doc["nodes"][j].get("name"): j for j in skin["joints"]}
    if not all(joints) or len(joints) != len(skin["joints"]):
        raise ValueError("The rig needs unique joint names")
    return joints


def compatible_joints(body, source, body_skin, source_skin):
    dest, donor = joint_map(body, body_skin), joint_map(source, source_skin)
    if dest.keys() != donor.keys():
        raise ValueError("Equipment and character have different joints")
    for name in dest:
        a, b = body["nodes"][dest[name]], source["nodes"][donor[name]]
        children = lambda d, n, joints: {d["nodes"][j]["name"] for j in n.get("children", []) if j in joints.values()}
        if children(body, a, dest) != children(source, b, donor):
            raise ValueError(f"Different joint hierarchy at {name}")
        for key, default in (("translation", (0, 0, 0)), ("rotation", (0, 0, 0, 1)), ("scale", (1, 1, 1)),
                             ("matrix", (1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1))):
            x, y = a.get(key, default), b.get(key, default)
            if key == "rotation" and sum(u*v for u, v in zip(x, y)) < 0:
                y = [-v for v in y]
            if math.dist(x, y) > .002 * max(1, math.hypot(*x)):
                raise ValueError(f"Equipment has a different rest pose at {name}")
    return [dest[source["nodes"][j]["name"]] for j in source_skin["joints"]]


def append_resources(target, source):
    """Relocate the source's single embedded buffer, leaving all payload bytes intact."""
    doc, src = target.doc, source.doc
    if len(src["buffers"]) != 1 or "uri" in src["buffers"][0] or any("uri" in i for i in src.get("images", [])):
        raise ValueError("Workshop parts must have embedded resources")
    if src.get("extensionsUsed"):
        raise ValueError("Workshop garment assembly supports core glTF PBR materials")
    keys = ("bufferViews", "accessors", "images", "samplers", "textures", "materials")
    offsets = {key: len(doc.get(key, [])) for key in keys}
    start = (len(target.binary) + 3) & ~3
    target.binary += bytes(start - len(target.binary)) + source.binary
    for view in src.get("bufferViews", []):
        view["byteOffset"] = start + view.get("byteOffset", 0)
    for acc in src.get("accessors", []):
        if "bufferView" in acc:
            acc["bufferView"] += offsets["bufferViews"]
        if "sparse" in acc:
            for field in ("indices", "values"):
                acc["sparse"][field]["bufferView"] += offsets["bufferViews"]
    for image in src.get("images", []):
        image["bufferView"] += offsets["bufferViews"]
    for texture in src.get("textures", []):
        texture["source"] += offsets["images"]
        if "sampler" in texture:
            texture["sampler"] += offsets["samplers"]
    for material in src.get("materials", []):
        for block in (material, material.get("pbrMetallicRoughness", {})):
            for key, value in block.items():
                if key.endswith("Texture"):
                    value["index"] += offsets["textures"]
    for key in keys:
        if src.get(key):
            doc.setdefault(key, []).extend(src[key])
    return offsets


def add_piece(body, body_index, slot, source):
    doc, src = body.doc, source.doc
    body_node = doc["nodes"][body_index]
    _, piece = skin_node(src)
    skin = src["skins"][piece["skin"]].copy()
    skin["joints"] = compatible_joints(doc, src, doc["skins"][body_node["skin"]], skin)
    offsets = append_resources(body, source)
    # The garment has its own bind space. Its inverse bind matrices must travel with the mesh.
    skin.pop("skeleton", None)
    skin["inverseBindMatrices"] += offsets["accessors"]
    mesh = src["meshes"][piece["mesh"]]
    for prim in mesh["primitives"]:
        for attrs in [prim["attributes"], *prim.get("targets", [])]:
            for key in attrs:
                attrs[key] += offsets["accessors"]
        if "indices" in prim:
            prim["indices"] += offsets["accessors"]
        if "material" in prim:
            prim["material"] += offsets["materials"]
    node = {k: v for k, v in piece.items() if k in ("name", "matrix", "rotation", "translation", "scale", "weights")}
    node.update(mesh=len(doc["meshes"]), skin=len(doc["skins"]), extras={"equipmentSlot": slot})
    doc["meshes"].append(mesh)
    doc["skins"].append(skin)
    parent = next((n for n in doc["nodes"] if body_index in n.get("children", [])),
                  doc["scenes"][doc.get("scene", 0)])
    parent["children" if "children" in parent else "nodes"].append(len(doc["nodes"]))
    doc["nodes"].append(node)


def motion_targets(doc, skin):
    """Allow tracks on named joints and their unambiguous armature ancestors."""
    mapping = joint_map(doc, skin)
    parents = {c:i for i,n in enumerate(doc["nodes"]) for c in n.get("children",[])}
    nodes = set(mapping.values())
    for joint in skin["joints"]:
        while joint in parents and parents[joint] not in nodes:
            joint = parents[joint]
            nodes.add(joint)
    for i in nodes:
        name = doc["nodes"][i].get("name")
        if name:
            if name in mapping and mapping[name] != i:
                raise ValueError("Ambiguous animation target: " + name)
            mapping[name] = i
    return mapping


def assemble(character, parts, motions=()):
    body = Glb(character)
    body_index, node = skin_node(body.doc)
    joints = motion_targets(body.doc, body.doc["skins"][node["skin"]])
    for slot, path in parts.items():
        add_piece(body, body_index, slot, Glb(path))
    for motion in motions:
        source = Glb(motion)
        offset = append_resources(body, source)["accessors"]
        for animation in source.doc["animations"]:
            for sampler in animation["samplers"]:
                sampler["input"] += offset
                sampler["output"] += offset
            for channel in animation["channels"]:
                target = channel["target"]
                target["node"] = joints[source.doc["nodes"][target["node"]]["name"]]
            body.doc.setdefault("animations", []).append(animation)
    return body
