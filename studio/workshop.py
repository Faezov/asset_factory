"""Workspace-scoped character assembly, saved outfits and downloads."""
from functools import lru_cache
import json
from pathlib import Path
import re
import tempfile
import uuid
import zipfile

from . import masks

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from starlette.background import BackgroundTask

from pipelines.characters.outfit import assemble, compatible_joints
from shared.character_glb import Glb
from shared.files import digest
from shared.rigs import rig_document, skeleton_id


class Outfit(BaseModel):
    character: str
    torso: str | None = None
    legs: str | None = None
    mask: bool = False
    clip: int = Field(default=0, ge=-1)
    speed: float = Field(default=1, ge=.25, le=2)
    pins: dict[str, str] = Field(default_factory=dict)


class NamedOutfit(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    outfit: Outfit
    id: str | None = None


@lru_cache(maxsize=256)
def _digest(path, inode, stamp, size):
    return digest(path)


def fingerprint(path):
    st = path.stat()
    return _digest(path, st.st_ino, st.st_ctime_ns, st.st_size)


def inventory(c):
    with c.db() as db:
        rows = db.execute("""SELECT v.id,v.path,v.number,v.info,a.name,a.category,j.params
            FROM library_versions v JOIN assets a ON a.id=v.asset LEFT JOIN jobs j ON j.id=v.source_job
            WHERE a.category IN ('Characters','Equipment') AND json_extract(v.info,'$.skins')=1
            ORDER BY a.name,v.number DESC""").fetchall()
    entries = {}
    for row in rows:
        info = json.loads(row["info"])
        params = json.loads(row["params"] or "{}")
        path = c.file(row["path"])
        if not path.is_file():
            continue
        if row["category"] == "Characters":
            slot = "character"
        else:
            slot = params.get("slot")
            words = (row["name"] + " " + row["path"]).lower()
            if slot == "vest" or (not slot and re.search(r"shirt|vest|cuirass|torso", words)):
                slot = "torso"
            elif not slot and re.search(r"trousers|pants|leggings", words):
                slot = "legs"
            if slot not in ("legs", "torso"):
                continue
        entry = dict(id=row["id"], name=f"{row['name']} · v{row['number']}", slot=slot,
                     path=path, clips=info["clips"])
        if params.get("character"):
            pinned = c.file(params["character"])
            if pinned.is_file():
                entry["target"] = pinned
        if slot == "torso":
            manifest = c.file(path.with_suffix(".body.json"))
            variant = c.file(path.with_suffix(".body.glb"))
            if manifest.is_file() and variant.is_file():
                entry.update(manifest=manifest, variant=variant)
        entries[row["id"]] = entry
    return entries


def fits(character, equipment):
    try:
        body = rig_document(character["path"])
        for path in {equipment["path"], equipment.get("target", equipment["path"])}:
            source = rig_document(path)
            compatible_joints(body, source, body["skins"][0], source["skins"][0])
        return True
    except (ValueError, KeyError, IndexError, OSError):
        return False


def motion_files(c, character, entries):
    rig = skeleton_id(rig_document(character["path"]))
    # Earlier CLI bakes used a body file digest. Read those folders through a
    # known character of the same skeleton, without moving user assets.
    folders = [c.file(f"animations/rigs/{rig}")]
    legacy = c.file("animations/workshop")
    if legacy.is_dir():
        for e in [character, *entries.values()]:
            if e["slot"] == "character" and skeleton_id(rig_document(e["path"])) == rig:
                folders.append(c.file(legacy / fingerprint(e["path"])))
    clips = {}
    for folder in dict.fromkeys(folders):
        for p in sorted(folder.glob("*.glb")):
            clips.setdefault(p.stem, c.file(p))
    with c.db() as db:
        rows = db.execute("SELECT path FROM motion_clips WHERE rig=? AND archived=0 ORDER BY rowid", (rig,)).fetchall()
    return [clips[name] for name in sorted(clips)] + [c.file(r["path"]) for r in rows if c.file(r["path"]).is_file()]


def resolve(c, state):
    entries = inventory(c)
    selected, hashes = {}, {}
    for slot in ("character", "torso", "legs"):
        key = getattr(state, slot)
        if not key and slot != "character":
            continue
        entry = entries.get(key)
        if not entry or entry["slot"] != slot:
            raise ValueError(f"The selected {slot} version is unavailable")
        actual = fingerprint(entry["path"])
        if state.pins.get(slot, actual) != actual:
            raise ValueError(f"The selected {slot} file has changed")
        if slot != "character" and not fits(selected["character"], entry):
            raise ValueError("This equipment was incompatible with this skeleton")
        selected[slot], hashes[slot] = entry, actual
    body = selected["character"]["path"]
    if state.mask:
        shirt = selected.get("torso", {})
        matched = masks.matching(c, shirt, hashes["character"], hashes["torso"]) if shirt else {}
        if not matched:
            raise ValueError("This torso has no matching body mask")
        shirt.update(matched)
        manifest = json.loads(shirt["manifest"].read_text())
        hashes["variant"] = fingerprint(shirt["variant"])
        for label, key in (("body", "character"), ("shirt", "torso"), ("variant", "variant")):
            if manifest.get(label+"_sha256") != hashes[key] or state.pins.get(key, hashes[key]) != hashes[key]:
                raise ValueError("Body mask does not match the selected body, shirt and variant")
        body = shirt["variant"]
    motions = motion_files(c, selected["character"], entries)
    clips = selected["character"]["clips"] + motions
    if state.pins.get("motion"):
        found = next((i for i,p in enumerate(motions) if fingerprint(p)==state.pins["motion"]),None)
        if found is None:
            raise ValueError("The saved motion is unavailable or has changed")
        state.clip = len(selected["character"]["clips"]) + found
    if state.clip >= len(clips):
        raise ValueError("The selected animation is unavailable")
    if state.clip >= len(selected["character"]["clips"]):
        hashes["motion"] = fingerprint(motions[state.clip - len(selected["character"]["clips"])])
        if state.pins.get("motion", hashes["motion"]) != hashes["motion"]:
            raise ValueError("The saved motion has changed")
    return selected, hashes, body, motions


def router(c):
    routes = APIRouter(prefix="/api/workshop")

    @routes.get("")
    def options(character: str = ""):
        entries = inventory(c)
        chars = [e for e in entries.values() if e["slot"] == "character"]
        chosen = entries.get(character) if character else next(
            (e for e in chars if e["path"].name == "bald_guy_walking.glb"), next(iter(chars), None))
        if character and (not chosen or chosen["slot"] != "character"):
            raise HTTPException(404, "Character version unavailable")
        body_hash = fingerprint(chosen["path"]) if chosen else ""
        garments = [e for e in entries.values() if e["slot"] != "character" and chosen and fits(chosen,e)]
        with c.db() as db:
            saved = [dict(r) | {"outfit": json.loads(r["outfit"])} for r in
                     db.execute("SELECT id,name,outfit FROM outfits ORDER BY name COLLATE NOCASE,id")]
        def public(e):
            has_mask = chosen and e["slot"] == "torso" and masks.matching(c,e,body_hash,fingerprint(e["path"]))
            return {k: e[k] for k in ("id", "name", "slot")} | {"mask": bool(has_mask)}
        files = motion_files(c,chosen,entries) if chosen else []
        return dict(motionPins=([None]*len(chosen["clips"])+[fingerprint(p) for p in files]) if chosen else [],
                    characters=[public(e) for e in chars], character=chosen["id"] if chosen else None,
                    equipment=[public(e) for e in garments], saved=saved,
                    clips=(["Walking" if len(chosen["clips"]) == 1 and "walking" in chosen["path"].stem.lower() else name
                            for name in chosen["clips"]] + [Glb(p).doc["animations"][0]["name"] for p in files]) if chosen else [])

    @routes.post("/mask")
    def build_mask(state: Outfit):
        try:
            selected, hashes, body, _ = resolve(c, state.model_copy(update={"mask": False, "clip": -1}))
            if "torso" not in selected:
                raise ValueError("Select an opaque torso garment")
            return masks.generate(c, body, selected["torso"]["path"], hashes["character"], hashes["torso"])
        except (OSError, ValueError, KeyError) as exc:
            raise HTTPException(422, str(exc)) from exc

    @routes.post("/save")
    def save(data: NamedOutfit):
        try:
            selected, pins, body, motions = resolve(c, data.outfit)
            # Apply the same rig/material compatibility checks to API clients and the preview.
            assemble(body, {k:v["path"] for k,v in selected.items() if k != "character"}, motions)
        except (ValueError, KeyError, IndexError, OSError) as e:
            raise HTTPException(422, str(e)) from e
        name = data.name.strip()
        if not name:
            raise HTTPException(422, "Give the outfit a name")
        state = data.outfit.model_dump() | {"pins": pins}
        key = data.id or uuid.uuid4().hex
        with c.db() as db:
            if data.id:
                if not db.execute("UPDATE outfits SET name=?, outfit=? WHERE id=?", (name,json.dumps(state),key)).rowcount:
                    raise HTTPException(404, "Saved outfit unavailable")
            else:
                db.execute("INSERT INTO outfits VALUES (?,?,?)", (key,name,json.dumps(state)))
        return dict(id=key, name=name, outfit=state)

    @routes.post("/model")
    def model(state: Outfit, bundle: bool = False):
        tmp = tempfile.TemporaryDirectory(dir=c.home / "tmp", prefix="outfit-")
        try:
            selected, pins, body, motions = resolve(c, state)
            pieces = {k:v["path"] for k,v in selected.items() if k != "character"}
            glb = assemble(body, pieces, motions)
            if state.mask:
                # The validated mask worker appends one filtered index stream to the original GLB.
                original = Glb(selected["character"]["path"])
                original_mesh = original.doc["meshes"][0]
                mesh = glb.doc["meshes"][0]
                indices = original_mesh["primitives"][0]["indices"]
                if (len(original_mesh["primitives"]) != 1 or len(mesh["primitives"]) != 1
                        or not glb.binary.startswith(original.binary)
                        or original.doc["accessors"][indices] != glb.doc["accessors"][indices]):
                    raise ValueError("Mask does not preserve the original body index stream")
                mesh.setdefault("extras", {})["assetFactoryBodyIndices"] = {
                    "full": indices, "masked": mesh["primitives"][0]["indices"]}
            glb.doc.setdefault("extras", {})["assetFactoryOutfit"] = state.model_dump() | {"pins": pins}
            out = Path(tmp.name) / "outfit.glb"
            glb.save(out)
            if bundle:
                out = out.with_suffix(".zip")
                with zipfile.ZipFile(out, "x", compression=zipfile.ZIP_STORED) as z:
                    z.write(out.with_suffix(".glb"), "outfit.glb")
                    for slot, entry in selected.items():
                        z.write(entry["path"], f"parts/{slot}.glb")
                    if state.mask:
                        z.write(body, "parts/torso.body.glb")
                        z.write(selected["torso"]["manifest"], "parts/torso.body.json")
                    z.writestr("outfit.json", json.dumps(glb.doc["extras"]["assetFactoryOutfit"], indent=2))
            return FileResponse(out, filename=out.name, media_type="application/zip" if bundle else "model/gltf-binary",
                                background=BackgroundTask(tmp.cleanup))
        except (ValueError, KeyError, IndexError, OSError, StopIteration) as e:
            tmp.cleanup()
            raise HTTPException(422, str(e)) from e
        except BaseException:
            tmp.cleanup()
            raise
    return routes
