"""Workspace-local SQLite catalog. Only GLB headers are read during discovery."""

import contextlib
import json
import os
from pathlib import Path
import re
import sqlite3
import stat
import time
import uuid
from config.paths import workspace_file
from shared.assets import ASSET_FOLDERS, CATEGORIES, describe, discovered_id, glb_info, publication


SCHEMA = """
CREATE TABLE IF NOT EXISTS motion_clips (
 id TEXT PRIMARY KEY, rig TEXT NOT NULL, name TEXT NOT NULL, path TEXT NOT NULL UNIQUE,
 archived INTEGER NOT NULL DEFAULT 0, provenance TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS outfits (id TEXT PRIMARY KEY, name TEXT NOT NULL, outfit TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS assets (
 id TEXT PRIMARY KEY, name TEXT NOT NULL, category TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS versions (
 id TEXT PRIMARY KEY, asset TEXT NOT NULL REFERENCES assets(id), number INTEGER NOT NULL,
 path TEXT NOT NULL UNIQUE, created REAL NOT NULL, stamp INTEGER NOT NULL,
 info TEXT NOT NULL, present INTEGER NOT NULL DEFAULT 1, thumbnail TEXT NOT NULL DEFAULT 'pending',
 source_job TEXT, UNIQUE(asset,number)
);
CREATE TABLE IF NOT EXISTS preferred_versions (
 asset TEXT PRIMARY KEY REFERENCES assets(id) ON DELETE CASCADE,
 version TEXT NOT NULL REFERENCES versions(id) ON DELETE CASCADE, stamp INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS removed_assets (
 asset TEXT PRIMARY KEY REFERENCES assets(id), removed_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS pending_deletions (
 asset TEXT PRIMARY KEY REFERENCES removed_assets(asset) ON DELETE CASCADE
);
CREATE VIEW IF NOT EXISTS library_versions AS
 SELECT v.* FROM versions v WHERE v.present=1
 AND NOT EXISTS (SELECT 1 FROM removed_assets r WHERE r.asset=v.asset);
CREATE TABLE IF NOT EXISTS jobs (
 id TEXT PRIMARY KEY, asset TEXT NOT NULL, name TEXT NOT NULL, kind TEXT NOT NULL DEFAULT 'prop',
 image TEXT NOT NULL, params TEXT NOT NULL, state TEXT NOT NULL, stage TEXT NOT NULL,
 created REAL NOT NULL, started REAL, finished REAL, error TEXT
);
"""


class Catalog:
    def __init__(self, root):
        self.root = Path(root).resolve()
        self.home = self.root / ".asset-factory"
        for name in ("jobs", "thumbs", "tmp"):
            (self.home / name).mkdir(parents=True, exist_ok=True)

    @contextlib.contextmanager
    def db(self):
        con = sqlite3.connect(self.home / "studio.sqlite3", timeout=20)
        con.row_factory = sqlite3.Row
        try:
            con.execute("PRAGMA foreign_keys=ON")
            with con:
                yield con
        finally:
            con.close()

    def init(self):
        with self.db() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript(SCHEMA)

    def file(self, relative):
        return workspace_file(self.root, relative)

    def scan(self):
        found = set()
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            publishing = {
                str(publication(r))
                for r in db.execute("SELECT asset,id,kind FROM jobs WHERE asset<>''")
            }
            known = {
                r["path"]: r
                for r in db.execute("""SELECT path,stamp,present,thumbnail,id,
                    json_type(info,'$.skins') IS NOT NULL AS rig_indexed FROM versions""")
            }
            for folder in ASSET_FOLDERS:
                for path in (self.root / folder).rglob("*.glb"):
                    # Equipped body sidecars belong to the character rather than the garment library.
                    if path.name.endswith(".body.glb") or not path.resolve().is_relative_to(
                        self.root
                    ):
                        continue
                    rel = path.relative_to(self.root)
                    # The worker registers managed outputs in the same transaction as job completion.
                    if str(rel) in publishing and str(rel) not in known:
                        continue
                    try:
                        stat = path.stat()
                        if str(rel) in known and known[str(rel)]["stamp"] == stat.st_mtime_ns:
                            if not known[str(rel)]["rig_indexed"]:
                                db.execute("UPDATE versions SET info=? WHERE path=?",
                                           (json.dumps(glb_info(path)), str(rel)))
                            if (
                                known[str(rel)]["thumbnail"] == "ready"
                                and not (
                                    self.home / "thumbs" / (known[str(rel)]["id"] + ".webp")
                                ).is_file()
                            ):
                                db.execute(
                                    "UPDATE versions SET thumbnail='pending' WHERE path=?",
                                    (str(rel),),
                                )
                            found.add(str(rel))
                            continue
                        info = glb_info(path)
                    except (OSError, ValueError, KeyError, IndexError, TypeError, AttributeError):
                        continue
                    found.add(str(rel))
                    if str(rel) in known:
                        db.execute(
                            """UPDATE versions SET stamp=?,info=?,present=1,thumbnail='pending'
                                      WHERE path=?""",
                            (stat.st_mtime_ns, json.dumps(info), str(rel)),
                        )
                        continue
                    key = discovered_id(rel)
                    name, category = describe(rel)
                    db.execute("INSERT OR IGNORE INTO assets VALUES(?,?,?)", (key, name, category))
                    db.execute(
                        "INSERT INTO versions(id,asset,number,path,created,stamp,info) VALUES(?,?,1,?,?,?,?)",
                        (key, key, str(rel), stat.st_mtime, stat.st_mtime_ns, json.dumps(info)),
                    )
            for path, row in known.items():
                if row["present"] != int(path in found):
                    db.execute(
                        "UPDATE versions SET present=? WHERE path=?", (int(path in found), path)
                    )

    def assets(self):
        with self.db() as db:
            rows = db.execute("""SELECT a.name,a.category,v.*,json_extract(j.params,'$.body_mask') AS masked,
                               p.version IS NOT NULL AS approved
                               FROM assets a JOIN library_versions v ON v.asset=a.id LEFT JOIN jobs j ON j.id=v.source_job
                               LEFT JOIN preferred_versions p ON p.asset=a.id AND p.version=v.id AND p.stamp=v.stamp
                               ORDER BY a.name COLLATE NOCASE,number DESC""").fetchall()
        groups = {}
        for row in rows:
            r = dict(row)
            asset = groups.setdefault(
                r["asset"], dict(id=r["asset"], name=r["name"], category=r["category"], versions=[])
            )
            asset["versions"].append(
                {k: r[k] for k in ("id", "number", "path", "created", "source_job")}
                | json.loads(r["info"])
                | {
                    "stamp": str(r["stamp"]), "approved": bool(r["approved"]),
                    "body_mask": bool(r["masked"]),
                    "fit_preview": bool(r["source_job"] and (self.home / "jobs" / r["source_job"] / "preview.jpg").is_file()),
                    "thumbnail": f"/api/versions/{r['id']}/thumbnail?t={r['stamp']}"
                    if r["thumbnail"] == "ready"
                    else None
                }
            )
        return list(groups.values())

    def removed_assets(self):
        with self.db() as db:
            return [dict(row) for row in db.execute("""
                SELECT a.id, a.name, (SELECT path FROM versions WHERE asset=a.id
                                     ORDER BY number LIMIT 1) AS path,
                       (SELECT count(*) FROM versions WHERE asset=a.id) AS version_count,
                       EXISTS(SELECT 1 FROM pending_deletions WHERE asset=a.id) AS deleting
                FROM removed_assets r JOIN assets a ON a.id=r.asset
                ORDER BY r.removed_at DESC, a.id
            """)]

    def set_removed(self, key, removed):
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            if not db.execute("SELECT 1 FROM assets WHERE id=?", (key,)).fetchone():
                raise KeyError(key)
            if removed:
                db.execute("INSERT OR IGNORE INTO removed_assets VALUES(?,?)", (key, time.time()))
            else:
                if db.execute("SELECT 1 FROM pending_deletions WHERE asset=?", (key,)).fetchone():
                    raise ValueError("Permanent deletion has started. Retry deletion to finish.")
                db.execute("DELETE FROM removed_assets WHERE asset=?", (key,))

    def delete_removed(self, key):
        with self.db() as db, contextlib.ExitStack() as handles:
            db.execute("BEGIN IMMEDIATE")
            if not db.execute("SELECT 1 FROM assets WHERE id=?", (key,)).fetchone():
                raise KeyError(key)
            if not db.execute("SELECT 1 FROM removed_assets WHERE asset=?", (key,)).fetchone():
                raise ValueError("Move the asset to Removed assets first.")
            if db.execute("SELECT 1 FROM jobs WHERE asset=? AND state IN ('queued','running')",
                          (key,)).fetchone():
                raise ValueError("Wait for the asset’s queued or running jobs to finish.")

            files = {}
            for v in db.execute("""SELECT v.id,path,stamp,json_extract(j.params,'$.body_mask') AS masked
                    FROM versions v LEFT JOIN jobs j ON j.id=v.source_job WHERE v.asset=?""", (key,)):
                path = Path(v["path"])
                if (not path.parts or path.parts[0] not in ASSET_FOLDERS or ".." in path.parts
                        or path.suffix != ".glb" or not re.fullmatch(r"[0-9a-f]+", v["id"])):
                    raise ValueError("Invalid version path in the catalog.")
                files[path] = v["stamp"]
                if v["masked"]:
                    files[path.with_suffix(".body.glb")] = None
                    files[path.with_suffix(".body.json")] = None
                for suffix in (".webp", ".log"):
                    files[Path(".asset-factory/thumbs") / (v["id"] + suffix)] = None

            # A second catalogued path may be a symlink to this GLB.
            models = {self.root / path for path in files if path.suffix == ".glb"}
            for row in db.execute("SELECT path FROM versions WHERE asset<>?", (key,)):
                other = self.root / row["path"]
                seen = set()
                while True:
                    other = Path(os.path.realpath(other.parent)) / other.name
                    if other in models:
                        raise ValueError(f"Another asset links to this model: {row['path']}")
                    if other in seen or not other.is_symlink():
                        break
                    seen.add(other)
                    other = other.parent / other.readlink()

            # Open and validate every parent before deleting anything. Unlink by directory
            # descriptor so a renamed directory or a symlink cannot redirect deletion.
            flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_DIRECTORY
            dirs = {Path("."): os.open(self.root, flags)}
            handles.callback(os.close, dirs[Path(".")])
            entries = []
            for path, stamp in files.items():
                parent = Path(".")
                try:
                    for part in path.parts[:-1]:
                        child = parent / part
                        if child not in dirs:
                            dirs[child] = os.open(part, flags, dir_fd=dirs[parent])
                            handles.callback(os.close, dirs[child])
                        parent = child
                except FileNotFoundError:
                    continue
                with contextlib.suppress(FileNotFoundError):
                    info = os.stat(path.name, dir_fd=dirs[parent], follow_symlinks=False)
                    if not (stat.S_ISREG(info.st_mode) or stat.S_ISLNK(info.st_mode)):
                        raise ValueError(f"Expected a file at {path}.")
                    if stamp is not None and stat.S_ISREG(info.st_mode) and info.st_mtime_ns != stamp:
                        raise ValueError(f"{path} has changed on disk. Rescan and review it before deleting.")
                entries.append((dirs[parent], path.name))

            # Record the confirmed intent before the first unlink. If interrupted, the
            # entry stays in Removed assets and only a deletion retry can finish it.
            db.execute("INSERT OR IGNORE INTO pending_deletions VALUES(?)", (key,))
            db.commit()
            db.execute("BEGIN IMMEDIATE")
            if not db.execute("SELECT 1 FROM pending_deletions WHERE asset=?", (key,)).fetchone():
                return  # Another request already completed this deletion.
            for parent_fd, name in entries:
                with contextlib.suppress(FileNotFoundError):
                    os.unlink(name, dir_fd=parent_fd)
            db.execute("UPDATE jobs SET asset='' WHERE asset=?", (key,))
            db.execute("DELETE FROM versions WHERE asset=?", (key,))
            db.execute("DELETE FROM removed_assets WHERE asset=?", (key,))
            db.execute("DELETE FROM assets WHERE id=?", (key,))

    def job(self, key):
        with self.db() as db:
            r = db.execute("SELECT * FROM jobs WHERE id=?", (key,)).fetchone()
        if r is None:
            raise KeyError(key)
        return self.job_dict(r)

    def job_dict(self, row):
        job = dict(row) | {"params": json.loads(row["params"])}
        if job["state"] == "running" and job["stage"] == "Generating mesh and textures":
            try:
                job["progress"] = json.loads(
                    (self.home / "jobs" / job["id"] / "progress.json").read_text()
                )
            except (FileNotFoundError, ValueError):
                pass
        return job

    def jobs(self):
        with self.db() as db:
            return [
                self.job_dict(r) for r in db.execute("SELECT * FROM jobs ORDER BY created DESC")
            ]

    def create_job(self, name, asset, image, params, kind="prop"):
        key = uuid.uuid4().hex
        with self.db() as db:
            if asset:
                db.execute("BEGIN IMMEDIATE")
                row = db.execute("""SELECT name,category FROM assets WHERE id=?
                    AND id NOT IN (SELECT asset FROM removed_assets)""", (asset,)).fetchone()
                if not row or row["category"] != CATEGORIES[kind]:
                    raise ValueError("Select a library asset of the same type for a new version")
                name = row["name"]
            db.execute(
                """INSERT INTO jobs(id,asset,name,kind,image,params,state,stage,created)
                       VALUES(?,?,?,?,?,?,'queued','Waiting',?)""",
                (
                    key,
                    asset or uuid.uuid4().hex,
                    name,
                    kind,
                    image,
                    json.dumps(params),
                    time.time(),
                ),
            )
        return key
