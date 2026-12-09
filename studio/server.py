"""Local Asset Factory HTTP interface."""

import asyncio
from contextlib import asynccontextmanager
import io
from pathlib import Path
import shutil
from typing import Literal
import subprocess
import sys
import time
import uuid
from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware
from PIL import Image, ImageOps
from shared.assets import CATEGORIES, glb_info
from .catalog import Catalog
from . import animations, refinement, workshop

HERE = Path(__file__).resolve().parent


def save_upload(upload, folder, kind):
    if Path(upload.filename or "").suffix.lower() == ".glb":
        if kind == "prop":
            raise ValueError("Prop generation requires an image")
        path = folder / "source.glb"
        with path.open("xb") as out:
            while chunk := upload.file.read(1024**2):
                if out.tell() + len(chunk) > 512 * 1024**2:
                    raise HTTPException(413, "GLB exceeds 512 MB")
                out.write(chunk)
        try:
            glb_info(path)
        except (KeyError, IndexError, TypeError, AttributeError) as exc:
            raise ValueError("Invalid GLB mesh") from exc
        return path
    data = upload.file.read(20 * 1024**2 + 1)
    if len(data) > 20 * 1024**2:
        raise HTTPException(413, "Image exceeds 20 MB")
    try:
        with Image.open(io.BytesIO(data)) as im:
            suffix = {"PNG": ".png", "JPEG": ".jpg", "WEBP": ".webp"}.get(im.format)
            if not suffix or im.width * im.height > 20000000:
                raise ValueError()
            if kind == "prop":
                path = folder / "source.png"
                ImageOps.exif_transpose(im).convert("RGBA").save(path)
            else:
                im.verify()
                path = folder / ("source" + suffix)
                path.write_bytes(data)
            return path
    except (OSError, ValueError, Image.DecompressionBombError) as exc:
        raise ValueError("Choose a PNG, JPEG or WebP under 20 megapixels") from exc


def app_for(workspace):
    c = Catalog(workspace)
    proc = None

    async def monitor():
        nonlocal proc
        last_scan = time.monotonic()
        while True:
            if time.monotonic() - last_scan >= 30:
                await asyncio.to_thread(c.scan)
                last_scan = time.monotonic()
            if proc is None or proc.poll() is not None:
                with c.db() as db:
                    pending = db.execute("""SELECT EXISTS(SELECT 1 FROM jobs WHERE state IN ('queued','running')) OR
                              EXISTS(SELECT 1 FROM library_versions WHERE thumbnail='pending')""").fetchone()[
                        0
                    ]
                if pending:
                    with (c.home / "worker.log").open("ab") as log:
                        proc = subprocess.Popen(
                            [sys.executable, "-m", "studio.worker", str(c.root)],
                            cwd=HERE.parent,
                            stdout=log,
                            stderr=subprocess.STDOUT,
                            start_new_session=True,
                        )
            await asyncio.sleep(1)

    @asynccontextmanager
    async def lifespan(app):
        c.init()
        await asyncio.to_thread(c.scan)
        task = asyncio.create_task(monitor())
        try:
            yield
        finally:
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass

    app = FastAPI(title="Asset Factory", lifespan=lifespan, docs_url=None, redoc_url=None)
    app.include_router(workshop.router(c))
    app.include_router(animations.router(c))
    app.include_router(refinement.router(c))
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1", "[::1]"])

    @app.middleware("http")
    async def local_mutations(req: Request, call_next):
        # A local browser may also visit remote sites. Accept edits only from the studio origin.
        from starlette.responses import JSONResponse

        if req.method == "POST" and req.headers.get("origin") not in (
            None,
            str(req.base_url).rstrip("/"),
        ):
            return JSONResponse({"detail": "Unexpected request origin"}, status_code=403)
        return await call_next(req)

    @app.get("/api/library")
    def library():
        motions = sorted(p.name for p in (c.root / "animations").glob("*.fbx")
                         if p.is_file() and p.resolve().is_relative_to(c.root))
        return {"assets": c.assets(), "removed": c.removed_assets(), "workspace": c.root.name, "motions": motions}

    def change_removal(key, removed):
        try:
            c.set_removed(key, removed)
        except KeyError:
            raise HTTPException(404, "Asset not found")
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc
        return {"removed": removed}

    @app.post("/api/assets/{key}/remove")
    def remove(key: str):
        return change_removal(key, True)

    @app.post("/api/assets/{key}/restore")
    def restore(key: str):
        return change_removal(key, False)

    @app.post("/api/assets/{key}/delete")
    def delete(key: str):
        try:
            c.delete_removed(key)
        except KeyError:
            raise HTTPException(404, "Asset not found")
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc
        except OSError as exc:
            raise HTTPException(409, f"Could not finish deletion: {exc}. Check the file and retry.") from exc
        return {"deleted": True}

    @app.post("/api/library/scan")
    def scan():
        c.scan()
        with c.db() as db:
            db.execute(
                "UPDATE versions SET thumbnail='pending' WHERE thumbnail='failed' AND present=1"
            )
        return library()

    def version(key):
        with c.db() as db:
            v = db.execute(
                "SELECT v.*,a.name,a.category FROM library_versions v JOIN assets a ON a.id=v.asset WHERE v.id=?",
                (key,),
            ).fetchone()
        if not v:
            raise HTTPException(404, "Version is unavailable")
        return v

    @app.get("/api/versions/{key}/model")
    def model(key: str, download: bool = False):
        v = version(key)
        p = c.file(v["path"])
        if not p.is_file():
            raise HTTPException(404, "Model file is missing")
        return FileResponse(
            p,
            media_type="model/gltf-binary",
            filename=f"{v['name']} v{v['number']}.glb" if download else None,
        )

    @app.get("/api/versions/{key}/thumbnail")
    def thumbnail(key: str):
        v = version(key)
        p = c.home / "thumbs" / (v["id"] + ".webp")
        if not p.is_file():
            raise HTTPException(404, "Thumbnail pending")
        return FileResponse(p, media_type="image/webp")

    @app.get("/api/versions/{key}/files/{role}")
    def product(key: str, role: Literal["body", "manifest", "preview"]):
        v = version(key)
        if not v["source_job"]:
            raise HTTPException(404, "Build product unavailable")
        j = c.job(v["source_job"])
        if role == "preview":
            path = c.home / "jobs" / j["id"] / "preview.jpg"
        elif j["params"].get("body_mask"):
            path = c.file(v["path"]).with_suffix(".body.glb" if role == "body" else ".body.json")
        else:
            raise HTTPException(404, "Body mask unavailable")
        if not path.is_file():
            raise HTTPException(404, "Build product unavailable")
        return FileResponse(path, filename=path.name if role != "preview" else None)

    @app.get("/api/jobs")
    def jobs():
        return c.jobs()

    @app.post("/api/jobs", status_code=201)
    def submit(
        name: str = Form(..., min_length=1, max_length=80),
        image: UploadFile | None = File(None),
        kind: Literal["prop", "character", "equipment"] = Form("prop"),
        triangles: int = Form(50000, ge=1000, le=1000000),
        steps: int = Form(12, ge=1, le=64),
        seed: int = Form(42, ge=0, le=4294967295),
        asset: str = Form(""),
        source_version: str = Form(""),
        character: str = Form(""),
        layer: str = Form(""),
        motion: str = Form("walking.fbx"),
        pose: Literal["T-pose", "A-pose", "No"] = Form("T-pose"),
        slot: Literal["torso", "legs", "vest"] = Form("legs"),
        clearance: float = Form(.010, ge=.0001, le=.08),
        body_mask: bool = Form(False),
    ):
        name = name.strip()
        if not name or any(ord(ch) < 32 for ch in name):
            raise HTTPException(422, "Enter an asset name")
        procedural = kind == "equipment" and slot == "vest"
        if (int(bool(image)) + int(bool(source_version))) != (0 if procedural else 1):
            raise HTTPException(422, "Choose one source image or mesh for an image-based build")
        folder = c.home / "inputs" / uuid.uuid4().hex
        folder.mkdir(parents=True)
        def relative(path):
            return str(path.relative_to(c.root))

        def pin_version(key, label, category=None):
            v = version(key)
            if category and v["category"] != category:
                raise ValueError(f"Choose a version from {category}")
            src = c.file(v["path"])
            dst = folder / label / src.name
            dst.parent.mkdir()
            shutil.copyfile(src, dst)
            info = glb_info(dst)
            if category and not (info["skins"] and info["clips"]):
                raise ValueError(f"The {label} must be skinned and animated")
            return relative(dst)

        try:
            source = ""
            if source_version:
                if kind == "prop":
                    raise ValueError("Prop generation requires an image")
                source = pin_version(source_version, "source")
            elif image:
                source = relative(save_upload(image, folder, kind))
            params = {"triangles": triangles}
            if source_version:
                params["source_version"] = source_version
            if kind == "prop":
                params.update(steps=steps, seed=seed)
            elif kind == "character":
                if motion != Path(motion).name or not motion.endswith(".fbx"):
                    raise ValueError("Choose a workspace animation")
                src = c.file(Path("animations") / motion)
                if not src.is_file():
                    raise ValueError("Animation unavailable")
                dst = folder / motion
                shutil.copyfile(src, dst)
                params.update(motion=relative(dst), pose=pose)
            else:
                if not character:
                    raise ValueError("Choose an animated character to fit")
                if body_mask and slot != "torso":
                    raise ValueError("Body masking requires a torso garment")
                if layer and procedural:
                    raise ValueError("The procedural vest is fitted directly to the character")
                params.update(character=pin_version(character, "character", CATEGORIES["character"]), character_version=character, slot=slot,
                              clearance=clearance, method="cage" if slot == "torso" else "auto", body_mask=body_mask)
                if layer:
                    params["layer"] = pin_version(layer, "layer", CATEGORIES["equipment"])
                    params["layer_version"] = layer
                if source.endswith(".glb") and glb_info(c.file(source))["skins"]:
                    raise ValueError("Select an unrigged source garment GLB")
                if procedural:
                    del params["triangles"]
            key = c.create_job(name, asset, source, params, kind)
        except (ValueError, OSError) as exc:
            shutil.rmtree(folder)
            raise HTTPException(422, str(exc)) from exc
        except Exception:
            shutil.rmtree(folder)
            raise
        return c.job(key)

    def get_job(key):
        try:
            return c.job(key)
        except KeyError:
            raise HTTPException(404, "Job not found")

    @app.post("/api/jobs/{key}/retry", status_code=201)
    def retry(key: str):
        j = get_job(key)
        if j["state"] not in ("failed", "interrupted"):
            raise HTTPException(409, "Only failed or interrupted jobs can be retried")
        # Reuse the reference, parameters and intended asset identity, including a first version.
        new = uuid.uuid4().hex
        with c.db() as db:
            inserted = db.execute(
                """INSERT INTO jobs(id,asset,name,kind,image,params,state,stage,created)
                SELECT ?,asset,name,kind,image,params,'queued','Waiting',? FROM jobs WHERE id=?
                AND asset<>'' AND asset NOT IN (SELECT asset FROM removed_assets)""",
                (new, time.time(), key),
            )
            if not inserted.rowcount:
                raise HTTPException(409, "This job belongs to a removed or deleted asset")
        return c.job(new)

    @app.get("/api/jobs/{key}/logs")
    def logs(key: str, offset: int = 0):
        j = get_job(key)
        p = c.home / "jobs" / key / "output.log"
        if not p.exists():
            return dict(text="", offset=0, state=j["state"])
        with p.open("rb") as f:
            f.seek(min(max(offset, 0), p.stat().st_size))
            data = f.read(65536)
            return dict(
                text=data.decode(errors="replace").replace("\r", "\n"),
                offset=f.tell(),
                state=j["state"],
            )

    @app.get("/")
    def index():
        return FileResponse(HERE / "static/index.html")

    app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")
    return app
