"""GLB inventory, library categories and stable version paths."""
import hashlib
import json
from pathlib import Path
import re
import struct

# Published folder names are part of the on-disk format.
FOLDERS = {"prop": "props", "character": "characters", "equipment": "equipment"}
CATEGORIES = {kind: folder.title() for kind, folder in FOLDERS.items()}
FOLDERS["environment"] = "generated"
CATEGORIES["environment"] = "Environments"
ASSET_FOLDERS = tuple(sorted(set(FOLDERS.values())))


def discovered_id(relative):
    """Existing imported files use the first 24 SHA-256 hex digits of their relative path."""
    return hashlib.sha256(relative.as_posix().encode()).hexdigest()[:24]


def publication(job):
    return Path(FOLDERS[job["kind"]]) / job["asset"] / (job["id"] + ".glb")


def glb_document(path):
    with path.open("rb") as stream:
        header = stream.read(20)
        if len(header) != 20:
            raise ValueError("Incomplete GLB")
        magic, version, length, n, tag = struct.unpack("<4sIII4s", header)
        if (
            (magic, version, tag) != (b"glTF", 2, b"JSON")
            or length != path.stat().st_size
            or not 0 < n <= min(length - 20, 32 * 1024**2)
        ):
            raise ValueError("Invalid GLB header")
        doc = json.loads(stream.read(n))
        if not isinstance(doc, dict) or not isinstance(doc.get("meshes"), list):
            raise ValueError("Invalid GLB mesh inventory")
    return doc


def glb_info(path):
    doc = glb_document(path)
    primitives = [p for m in doc.get("meshes", []) for p in m["primitives"]]
    triangles = 0
    for p in primitives:
        key = p.get("indices", p["attributes"]["POSITION"])
        count = doc["accessors"][key]["count"]
        mode = p.get("mode", 4)
        triangles += count // 3 if mode == 4 else max(0, count - 2) if mode in (5, 6) else 0
    if not primitives:
        raise ValueError("GLB contains no mesh")
    return dict(
        triangles=triangles,
        meshes=len(doc["meshes"]),
        skins=len(doc.get("skins", [])),
        materials=len(doc.get("materials", [])),
        clips=[a.get("name") or f"Clip {i + 1}" for i, a in enumerate(doc.get("animations", []))],
        bytes=path.stat().st_size,
    )


def describe(rel):
    top = rel.parts[0]
    stem = re.sub(r"_[0-9a-f]{8}$", "", rel.stem)
    if top == "equipment":
        stem = rel.parent.name if rel.parent.name != "equipment" else stem
    name = re.sub(r"[_-]+", " ", stem).strip().capitalize()
    if stem.lower() == "uaz452":
        name = "UAZ-452"
    if top == "characters":
        category = CATEGORIES["character"]
    elif top == "equipment":
        category = CATEGORIES["equipment"]
    elif re.search(r"birch|pine|terrain|tree|forest", stem, re.I):
        category = "Environments"
    elif re.search(r"shirt|trousers|armor|armour|vest|helmet", stem, re.I):
        category = CATEGORIES["equipment"]
    elif re.search(r"human|male|female|ranger|villager|dwarf|bald|character", stem, re.I):
        category = CATEGORIES["character"]
    else:
        category = CATEGORIES["prop"]
    return name, category
