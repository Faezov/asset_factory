"""Rig-scoped local animation library and exports using the existing FBX retargeter."""

import json
import shutil
import sqlite3
import struct
import subprocess
import tempfile
import uuid
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from starlette.background import BackgroundTask

from config.paths import APP_ROOT
from pipelines.characters.motion_clip import duration, extract
from pipelines.characters.outfit import assemble, motion_targets
from shared.character_glb import Glb
from shared.rigs import rig_document, skeleton_id
from studio.workshop import fingerprint, inventory, motion_files


class Edit(BaseModel):
    character: str
    clip: str
    name: str = Field(min_length=1, max_length=80)
    start: float = Field(default=0, ge=0)
    end: float | None = Field(default=None, gt=0)
    loop: bool = True


class Selection(BaseModel):
    character: str
    clips: list[str] = Field(min_length=1)


def character(c, key):
    entries = inventory(c)
    e = entries.get(key)
    if not e or e["slot"] != "character":
        raise HTTPException(404, "Character version unavailable")
    return e, entries, skeleton_id(rig_document(e["path"]))


def tracks(c, key):
    entry, entries, rig = character(c, key)
    body = entry["path"]
    with c.db() as db:
        managed = {
            c.file(r["path"]): r
            for r in db.execute("SELECT * FROM motion_clips WHERE rig=?", (rig,))
        }
    clips = {}

    def add(path, model, index, ident, kind):
        a = model.doc["animations"][index]
        name = a.get("name") or f"Clip {index + 1}"
        if (
            kind == "Embedded"
            and len(model.doc["animations"]) == 1
            and "walking" in body.stem.lower()
        ):
            name = "Walking"
        clips[ident] = {
            "id": ident,
            "name": name,
            "index": index,
            "path": path,
            "kind": kind,
            "duration": duration(model, index),
            "loop": a.get("extras", {}).get("loop", True),
        }

    model = Glb(body)
    for i in range(len(model.doc.get("animations", []))):
        add(body, model, i, f"embedded-{i}", "Embedded")
    for path in motion_files(c, entry, entries):
        row = managed.get(path)
        ident = row["id"] if row else "prepared-" + fingerprint(path)
        add(path, Glb(path), 0, ident, "Library" if row else "Prepared")
    return body, rig, clips


def check_targets(source, index, body):
    doc = rig_document(body)
    allowed = motion_targets(doc, doc["skins"][0])
    if not 0 <= index < len(source.doc.get("animations", [])):
        raise ValueError("Choose an available source clip index")
    for channel in source.doc["animations"][index]["channels"]:
        n = source.doc["nodes"][channel["target"]["node"]]
        if n.get("name") not in allowed:
            raise ValueError("Unsupported animation target: " + str(n.get("name")))


def publish(c, rig, folder, name, provenance):
    key = uuid.uuid4().hex
    dest = c.file(Path("animations/library") / key)
    dest.parent.mkdir(parents=True, exist_ok=True)
    with c.db() as db:
        db.execute("BEGIN IMMEDIATE")
        if db.execute(
            "SELECT 1 FROM motion_clips WHERE rig=? AND name=? COLLATE NOCASE",
            (rig, name),
        ).fetchone():
            raise ValueError("A library clip already has that name")
        db.execute(
            "INSERT INTO motion_clips VALUES(?,?,?,?,0,?)",
            (
                key,
                rig,
                name,
                str((dest / "clip.glb").relative_to(c.root)),
                json.dumps(provenance),
            ),
        )
        folder.rename(dest)
    return {"id": key, "name": name}


def label(name):
    name = name.strip()
    if not name or len(name) > 80 or any(ord(ch) < 32 for ch in name):
        raise ValueError("Enter a clip name of up to 80 characters")
    return name


def router(c):
    routes = APIRouter(prefix="/api/animations")

    @routes.get("")
    def library(character_id: str):
        _body, rig, clips = tracks(c, character_id)
        with c.db() as db:
            archived = [
                dict(r)
                for r in db.execute(
                    "SELECT id,name FROM motion_clips WHERE rig=? AND archived=1 ORDER BY name",
                    (rig,),
                )
            ]
        return {
            "clips": [
                {k: v for k, v in item.items() if k not in ("path", "index")}
                for item in clips.values()
            ],
            "archived": archived,
            "sources": sorted(
                p.name
                for p in (c.root / "animations").glob("*.fbx")
                if p.resolve().is_relative_to(c.root)
            ),
        }

    @routes.post("/import", status_code=201)
    def import_clip(
        character_id: str = Form(...),
        name: str = Form(...),
        file: Annotated[UploadFile | None, File()] = None,
        workspace_fbx: str = Form(""),
        source_index: int = Form(0, ge=0),
    ):
        entry, _, rig = character(c, character_id)
        body = entry["path"]
        try:
            name = label(name)
            if bool(file) == bool(workspace_fbx):
                raise ValueError("Choose one uploaded motion or workspace FBX")
            with tempfile.TemporaryDirectory(dir=c.home / "tmp") as tmp:
                work = Path(tmp)
                folder = work / "entry"
                folder.mkdir()
                if file:
                    suffix = Path(file.filename or "").suffix.lower()
                    if suffix not in (".fbx", ".glb"):
                        raise ValueError("Choose an FBX or a compatible animated GLB")
                    source = folder / ("source" + suffix)
                    with source.open("xb") as dest:
                        while chunk := file.file.read(1024**2):
                            if dest.tell() + len(chunk) > 256 * 1024**2:
                                raise ValueError("Motion exceeds 256 MiB")
                            dest.write(chunk)
                    origin = Path(file.filename).name
                else:
                    if Path(
                        workspace_fbx
                    ).name != workspace_fbx or not workspace_fbx.endswith(".fbx"):
                        raise ValueError("Invalid workspace FBX")
                    origin = workspace_fbx
                    source = folder / "source.fbx"
                    shutil.copyfile(c.file(Path("animations") / workspace_fbx), source)
                if source.suffix == ".fbx":
                    if source_index:
                        raise ValueError("FBX retargeting uses its active action")
                    worker = APP_ROOT / "pipelines/characters/workshop_motions.py"
                    proc = subprocess.run(
                        [
                            "blender",
                            "-b",
                            "--factory-startup",
                            "--disable-autoexec",
                            "--python-exit-code",
                            "1",
                            "-P",
                            worker,
                            "--",
                            body,
                            source,
                            "--output-dir",
                            work,
                        ],
                        check=False,
                        capture_output=True,
                        text=True,
                    )
                    if proc.returncode:
                        log = (proc.stdout + proc.stderr).strip().splitlines()
                        reason = next(
                            (l for l in reversed(log) if "Error:" in l),
                            "No compatible animated armature",
                        )
                        raise ValueError("FBX retargeting failed. " + reason)
                    baked = work / "source.glb"
                else:
                    baked = source
                    doc = Glb(baked).doc
                    source_rig = (
                        skeleton_id(doc)
                        if doc.get("skins")
                        else doc.get("extras", {}).get("assetFactoryRig")
                    )
                    if source_rig != rig:
                        raise ValueError(
                            "GLB rest skeleton differs. Import the source FBX to retarget it."
                        )
                source_model = Glb(baked)
                check_targets(source_model, source_index, body)
                loop = (
                    source_model.doc["animations"][source_index]
                    .get("extras", {})
                    .get("loop", True)
                )
                extract(
                    baked, source_index, folder / "clip.glb", name, 0, None, loop, rig
                )
                return publish(
                    c,
                    rig,
                    folder,
                    name,
                    {"source": origin, "source_index": source_index},
                )
        except (
            OSError,
            ValueError,
            KeyError,
            IndexError,
            TypeError,
            struct.error,
            sqlite3.IntegrityError,
        ) as ex:
            raise HTTPException(422, str(ex)) from ex

    @routes.post("/edit", status_code=201)
    def edit(request: Edit):
        body, rig, clips = tracks(c, request.character)
        if request.clip not in clips:
            raise HTTPException(404, "Animation unavailable")
        src = clips[request.clip]
        try:
            name = label(request.name)
            with tempfile.TemporaryDirectory(dir=c.home / "tmp") as tmp:
                folder = Path(tmp) / "entry"
                folder.mkdir()
                check_targets(Glb(src["path"]), src["index"], body)
                extract(
                    src["path"],
                    src["index"],
                    folder / "clip.glb",
                    name,
                    request.start,
                    request.end,
                    request.loop,
                    rig,
                )
                return publish(
                    c,
                    rig,
                    folder,
                    name,
                    request.model_dump() | {"source_sha256": fingerprint(src["path"])},
                )
        except (OSError, ValueError, KeyError, IndexError) as ex:
            raise HTTPException(422, str(ex)) from ex

    @routes.post("/{key}/archive")
    def archive(key: str, restore: bool = False):
        with c.db() as db:
            if not db.execute(
                "UPDATE motion_clips SET archived=? WHERE id=?", (not restore, key)
            ).rowcount:
                raise HTTPException(404, "Library clip unavailable")
        return {"archived": not restore}

    @routes.post("/model")
    def model(request: Selection):
        body, _, clips = tracks(c, request.character)
        if len(set(request.clips)) != len(request.clips) or any(
            k not in clips for k in request.clips
        ):
            raise HTTPException(422, "Select distinct available animations")
        selected = [clips[k] for k in request.clips]
        external = [s for s in selected if s["kind"] != "Embedded"]
        work = tempfile.TemporaryDirectory(dir=c.home / "tmp")
        try:
            glb = assemble(body, {}, [s["path"] for s in external])
            animations = glb.doc["animations"]
            ext = iter(animations[len(animations) - len(external) :])
            output = []
            used = set()
            for s in selected:
                a = animations[s["index"]] if s["kind"] == "Embedded" else next(ext)
                title = s["name"]
                i = 2
                while title in used:
                    title = f"{s['name']} ({i})"
                    i += 1
                used.add(title)
                output.append(a | {"name": title})
            glb.doc["animations"] = output
            path = Path(work.name) / "character-animations.glb"
            glb.save(path)
            return FileResponse(
                path,
                filename=path.name,
                media_type="model/gltf-binary",
                background=BackgroundTask(work.cleanup),
            )
        except BaseException:
            work.cleanup()
            raise

    return routes
