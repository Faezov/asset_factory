"""Review and refine a pinned version of a visible library asset."""
import json
from pathlib import Path
import shutil
from typing import Literal
import uuid

from pipelines.refine import material_info
from shared.assets import CATEGORIES
from shared.character_glb import Glb
from shared.files import digest
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field


class VersionRequest(BaseModel):
    stamp: str


class GeometryEdit(VersionRequest):
    triangles: int = Field(ge=1)


class MaterialEdit(VersionRequest):
    material: int = Field(ge=0)
    color: str | None = Field(default=None, pattern=r"^#[0-9a-fA-F]{6}$")
    roughness: float | None = Field(default=None, ge=0, le=1)
    metallic: float | None = Field(default=None, ge=0, le=1)


def source_version(c, key, stamp=None):
    with c.db() as db:
        row = db.execute("""SELECT v.*,a.category,a.name,j.params FROM library_versions v
            JOIN assets a ON a.id=v.asset LEFT JOIN jobs j ON j.id=v.source_job WHERE v.id=?""", (key,)).fetchone()
    if not row:
        raise HTTPException(404, "Version unavailable")
    path = c.file(row["path"])
    if not path.is_file() or (stamp is not None and
            (str(row["stamp"]) != stamp or path.stat().st_mtime_ns != row["stamp"])):
        raise HTTPException(409, "Version changed. Rescan and review again.")
    return row, path


def queue_edit(c, key, stamp, edit):
    row, source = source_version(c, key, stamp)
    previous = json.loads(row["params"] or "{}")
    params = {k: previous[k] for k in ("slot", "character", "character_version") if k in previous}
    params.update(refinement=edit, source_version=key, generator_job=previous.get("generator_job", row["source_job"]))
    folder = c.home / "inputs" / uuid.uuid4().hex
    folder.mkdir(parents=True)
    try:
        pinned = folder / "source.glb"
        shutil.copyfile(source, pinned)
        if source.stat().st_mtime_ns != row["stamp"]:
            raise ValueError("Source changed during copy")
        if edit["operation"] == "geometry" and edit["triangles"] >= json.loads(row["info"])["triangles"]:
            raise ValueError("Choose a target below the candidate triangle count")
        if edit["operation"] == "material":
            if edit["material"] >= len(material_info(Glb(pinned))):
                raise ValueError("Material is unavailable")
            if row["category"] == "Equipment" and c.file(source.with_suffix(".body.json")).is_file():
                for suffix in (".body.json",".body.glb"):
                    shutil.copyfile(c.file(source.with_suffix(suffix)), pinned.with_suffix(suffix))
                manifest = json.loads(pinned.with_suffix(".body.json").read_text())
                if digest(pinned) != manifest["shirt_sha256"] or digest(pinned.with_suffix(".body.glb")) != manifest["variant_sha256"]:
                    raise ValueError("Source mask files do not match the garment")
                params.update(body_mask=True, mask_body_sha256=manifest["body_sha256"])
                edit["preserve_mask"] = True
        kind = next(k for k,v in CATEGORIES.items() if v == row["category"])
        job = c.create_job(row["name"], row["asset"], str(pinned.relative_to(c.root)), params, kind)
    except BaseException:
        shutil.rmtree(folder)
        raise
    return {"id":job}


def router(c):
    routes = APIRouter(prefix="/api/refinement")

    @routes.post("/{key}/approve")
    def approve(key: str, request: VersionRequest):
        with c.db() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT asset,path,stamp FROM library_versions WHERE id=?", (key,)).fetchone()
            if not row:
                raise HTTPException(404, "Version unavailable")
            path = c.file(row["path"])
            if not path.is_file() or str(row["stamp"]) != request.stamp or path.stat().st_mtime_ns != row["stamp"]:
                raise HTTPException(409, "This version changed. Rescan the library and review it again.")
            db.execute("""INSERT INTO preferred_versions(asset,version,stamp) VALUES(?,?,?)
                ON CONFLICT(asset) DO UPDATE SET version=excluded.version, stamp=excluded.stamp""",
                (row["asset"], key, row["stamp"]))
        return {"preferred": key}

    @routes.get("/{key}/settings")
    def settings(key: str):
        row, path = source_version(c, key)
        return {"materials": material_info(Glb(path))}

    @routes.post("/{key}/material", status_code=201)
    def material(key: str, request: MaterialEdit):
        edit = request.model_dump(exclude={"stamp"}, exclude_none=True)
        if len(edit) == 1:
            raise HTTPException(422, "Change at least one material factor")
        try:
            return queue_edit(c, key, request.stamp, dict(operation="material", **edit))
        except (OSError, ValueError, KeyError) as ex:
            raise HTTPException(422, str(ex)) from ex

    @routes.post("/{key}/geometry", status_code=201)
    def geometry(key: str, request: GeometryEdit):
        try:
            return queue_edit(c, key, request.stamp, dict(operation="geometry", triangles=request.triangles))
        except (OSError, ValueError) as ex:
            raise HTTPException(422, str(ex)) from ex

    return routes
