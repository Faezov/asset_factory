"""One durable, exclusive worker for generation and lower-priority library previews."""

import fcntl
import json
import os
import shutil
from pathlib import Path
import subprocess
import sys
import tempfile
import time
from PIL import Image
from config.paths import APP_ROOT, WORKSPACE_ENV
from pipelines.jobs import build_command, staged_model
from shared.assets import CATEGORIES, glb_info, publication
from .builds import STAGES
from .catalog import Catalog



def stage(c, key, text):
    with c.db() as db:
        db.execute("UPDATE jobs SET stage=? WHERE id=?", (text, key))


def generate(c, j, lock):
    key = j["id"]
    directory = c.home / "jobs" / key
    directory.mkdir(exist_ok=True)
    log = directory / "output.log"
    raw = directory / "output"
    raw.mkdir(exist_ok=True)
    target = c.root / publication(j)
    target.parent.mkdir(parents=True, exist_ok=True)
    with log.open("a", buffering=1) as stream:
        if not target.exists():
            model = staged_model(directory, j)
            if model is None:
                cmd = build_command(c.root, j, directory)
                print(f"Build: {j['kind']}\nSettings: {json.dumps(j['params'])}", file=stream)
                if "refinement" in j["params"]:
                    stage(c, key, "Refining " + j["params"]["refinement"]["operation"])
                    result = subprocess.run(cmd, cwd=APP_ROOT, stdout=stream, stderr=subprocess.STDOUT,
                                            pass_fds=(lock.fileno(),))
                else:
                    stage(c, key, "Waiting for GPU")
                    runtime = Path(os.environ.get("XDG_RUNTIME_DIR") or tempfile.gettempdir())
                    with (runtime / f"asset-factory-gpu-{os.getuid()}.lock").open("a") as gpu:
                        fcntl.flock(gpu, fcntl.LOCK_EX)
                        stage(c, key, STAGES[j["kind"]])
                        result = subprocess.run(cmd, cwd=APP_ROOT, env={**os.environ, WORKSPACE_ENV: str(c.root)}, stdout=stream, stderr=subprocess.STDOUT,
                                                pass_fds=(lock.fileno(), gpu.fileno()))
                if result.returncode:
                    raise RuntimeError(f"{Path(cmd[2]).name} exited with code {result.returncode}; see execution log")
                if "refinement" not in j["params"] and j["kind"] == "equipment" and j["params"]["slot"] == "vest":
                    (directory / "vest/vest.glb").replace(raw / "model.glb")
                model = staged_model(directory, j)
            if model is None:
                raise ValueError("Builder did not produce its final GLB")
        else:
            model = target
        stage(c, key, "Validating GLB")
        info = glb_info(model)
        if not info["triangles"]:
            raise ValueError("Generated GLB has no triangles")
        if j["kind"] in ("character", "equipment") and "refinement" not in j["params"]:
            from pipelines.characters.build_character import verify
            verify(model, j["params"].get("triangles", info["triangles"]))
        if j["params"].get("body_mask"):
            from shared.files import digest
            # A crash can leave a sidecar at its destination before the main GLB moves.
            body, manifest = (target.with_suffix(suffix) for suffix in (".body.glb", ".body.json"))
            variant = body if body.is_file() else raw / "model.body.glb"
            receipt = manifest if manifest.is_file() else raw / "model.body.json"
            hashes = json.loads(receipt.read_text())
            inputs = {"shirt": model, "variant": variant}
            if j["params"].get("character"):
                inputs["body"] = c.file(j["params"]["character"])
            elif hashes.get("body_sha256") != j["params"].get("mask_body_sha256"):
                raise ValueError("Body mask manifest mismatch for body")
            for label, path in inputs.items():
                if hashes.get(label + "_sha256") != digest(path):
                    raise ValueError(f"Body mask manifest mismatch for {label}")
            if variant != body:
                variant.replace(body)
            if receipt != manifest:
                receipt.replace(manifest)
        if j["kind"] == "equipment":
            preview = directory / "review/preview.jpg"
            release = directory / "fit/release.json"
            if release.is_file():
                preview = Path(json.loads(release.read_text())["candidate"]) / "preview.jpg"
            if preview.is_file() and preview.resolve().is_relative_to(directory):
                shutil.copyfile(preview, directory / "preview.jpg")
        if model != target:
            model.replace(target)
        print(
            f"Validated {info['triangles']:,} triangles; {info['materials']} materials.",
            file=stream,
        )
        now = time.time()
        with c.db() as db:
            db.execute(
                "INSERT OR IGNORE INTO assets VALUES(?,?,?)", (j["asset"], j["name"], CATEGORIES[j["kind"]])
            )
            number = db.execute(
                "SELECT COALESCE(MAX(number),0)+1 FROM versions WHERE asset=?", (j["asset"],)
            ).fetchone()[0]
            db.execute(
                """INSERT INTO versions(id,asset,number,path,created,stamp,info,source_job)
                          VALUES(?,?,?,?,?,?,?,?)""",
                (
                    key,
                    j["asset"],
                    number,
                    str(target.relative_to(c.root)),
                    now,
                    target.stat().st_mtime_ns,
                    json.dumps(info),
                    key,
                ),
            )
            db.execute(
                "UPDATE jobs SET state='completed',stage='Complete',finished=? WHERE id=?",
                (now, key),
            )
        print(f"Saved version {number}: {target.relative_to(c.root)}", file=stream)


def thumbnail(c, row, lock):
    stamp = row["stamp"]
    key = row["id"]
    target = c.home / "thumbs" / (key + ".webp")
    try:
        with tempfile.TemporaryDirectory(dir=c.home / "tmp") as tmp:
            cmd = [
                sys.executable,
                str(APP_ROOT / "render3d.py"),
                str(c.file(row["path"])),
                "--preview",
                "--start",
                "1",
                "--end",
                "1",
                "--side",
                "front",
                "--yaw",
                "35",
                "--elevation",
                "13",
                "--lighting",
                "studio",
                "--engine",
                "cycles",
                "--device",
                "cpu",
                "--samples",
                "4",
                "--size",
                "360",
                "-o",
                tmp,
            ]
            # Keep a pipe between Blender's launcher and the workspace log. Some
            # Snap launchers cannot inherit a log descriptor in a hidden directory.
            with (c.home / "thumbs" / (key + ".log")).open("wb") as log:
                with subprocess.Popen(
                    cmd, env={**os.environ, WORKSPACE_ENV: str(c.root)}, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, pass_fds=(lock.fileno(),)
                ) as process:
                    shutil.copyfileobj(process.stdout, log)
                    if process.wait():
                        raise RuntimeError(
                            f"Thumbnail renderer exited with code {process.returncode}"
                        )
            with Image.open(Path(tmp) / "preview_0001.png") as im:
                image = im.convert("RGBA")
                box = image.getchannel("A").getbbox()
                if not box:
                    raise ValueError("Empty model thumbnail")
                image.crop(box).save(Path(tmp) / "thumb.webp", quality=87)
            (Path(tmp) / "thumb.webp").replace(target)
        state = "ready"
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
        with (c.home / "thumbs" / (key + ".log")).open("a") as log:
            print(str(exc), file=log)
        state = "failed"
    with c.db() as db:
        updated = db.execute("UPDATE versions SET thumbnail=? WHERE id=? AND stamp=?", (state, key, stamp))
        if not updated.rowcount and not db.execute("SELECT 1 FROM versions WHERE id=?", (key,)).fetchone():
            # The asset was permanently deleted while Blender rendered the preview.
            target.unlink(missing_ok=True)
            target.with_suffix(".log").unlink(missing_ok=True)


def main(root):
    c = Catalog(root)
    with (c.home / "worker.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return
        # A generator inherits the lock, so recovery cannot race a surviving GPU process.
        with c.db() as db:
            for j in db.execute("SELECT * FROM jobs WHERE state='running'").fetchall():
                saved = c.root / publication(j)
                try:
                    recoverable = saved.is_file() or staged_model(c.home / "jobs" / j["id"], j) is not None
                except ValueError:
                    recoverable = False
                state = "queued" if recoverable else "interrupted"
                db.execute(
                    "UPDATE jobs SET state=?,stage=?,error=? WHERE id=?",
                    (
                        state,
                        "Recovering" if recoverable else "Interrupted",
                        None
                        if recoverable
                        else "Worker stopped before saving a GLB. Retry to generate this version.",
                        j["id"],
                    ),
                )
        while True:
            with c.db() as db:
                row = db.execute(
                    "SELECT * FROM jobs WHERE state='queued' ORDER BY created LIMIT 1"
                ).fetchone()
                if row:
                    db.execute(
                        "UPDATE jobs SET state='running',stage='Starting',started=?,error=NULL WHERE id=?",
                        (time.time(), row["id"]),
                    )
                else:
                    preview = db.execute("""SELECT v.* FROM library_versions v JOIN assets a ON a.id=v.asset
                       WHERE thumbnail='pending'
                       ORDER BY (source_job IS NOT NULL) DESC,(a.category='Props') DESC,
                       (v.path LIKE 'equipment/%' OR v.path LIKE 'characters/%') DESC,created DESC LIMIT 1""").fetchone()
            if row:
                try:
                    generate(c, c.job_dict(row), lock)
                except Exception as exc:
                    with c.db() as db:
                        db.execute(
                            "UPDATE jobs SET state='failed',stage='Failed',error=?,finished=? WHERE id=?",
                            (str(exc), time.time(), row["id"]),
                        )
                    with (c.home / "jobs" / row["id"] / "output.log").open("a") as log:
                        print(str(exc), file=log)
            elif preview:
                thumbnail(c, preview, lock)
            else:
                return


if __name__ == "__main__":
    main(sys.argv[1])
