"""Review and refine a pinned version of a visible library asset."""
import json
import shutil
import uuid

from pipelines.refine import material_info
from shared.assets import CATEGORIES, glb_document
from shared.files import digest
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field


class VersionRequest(BaseModel):
    stamp: str


class GeometryEdit(VersionRequest):
    triangles: int = Field(ge=1)


class Regenerate(VersionRequest):
    model_config = ConfigDict(extra="forbid")
    triangles: int | None = Field(default=None, ge=1000, le=1000000)
    steps: int | None = Field(default=None, ge=1, le=64)
    seed: int | None = Field(default=None, ge=0, le=4294967295)
    clearance: float | None = Field(default=None, ge=.0001, le=.08)


def generation_recipe(c, row):
    previous = json.loads(row["params"] or "{}")
    key = previous.get("generator_job") if "refinement" in previous else row["source_job"]
    if not key:
        return None
    try:
        job = c.job(key)
    except KeyError:
        return None
    params = job["params"]
    if (job["asset"] != row["asset"] or job["state"] != "completed" or
            job["kind"] not in ("prop", "equipment", "character") or "refinement" in params):
        return None
    inputs = [params[k] for k in ("motion", "character", "layer") if k in params]
    if params.get("slot") != "vest":
        inputs.append(job["image"])
    if not all(p and c.file(p).is_file() for p in inputs):
        return None
    return job


def adjustable(params):
    return {k: params[k] for k in ("triangles", "steps", "seed", "clearance") if k in params}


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
            if edit["material"] >= len(material_info(glb_document(pinned))):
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
        job = generation_recipe(c, row)
        return {"materials": material_info(glb_document(path)), "recipe": adjustable(job["params"]) if job else None,
                "has_mask": row["category"] == "Equipment" and c.file(path.with_suffix(".body.json")).is_file()}

    @routes.post("/{key}/regenerate", status_code=201)
    def regenerate(key: str, request: Regenerate):
        row, _ = source_version(c, key, request.stamp)
        job = generation_recipe(c, row)
        if not job:
            raise HTTPException(409, "Saved generation inputs are unavailable. Choose new inputs.")
        overrides = request.model_dump(exclude={"stamp"}, exclude_none=True)
        if overrides.keys() - adjustable(job["params"]).keys():
            raise HTTPException(422, "These controls do not apply to this generator")
        try:
            key = c.create_job(row["name"], row["asset"], job["image"], job["params"] | overrides, job["kind"])
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc
        return {"id": key}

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
