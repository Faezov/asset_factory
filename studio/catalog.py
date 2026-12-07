"""Workspace-local SQLite catalog. Only GLB headers are read during discovery."""

import contextlib
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import stat
import struct
import time
import uuid
from .builds import CATEGORIES, publication

ASSET_FOLDERS = ("characters", "equipment", "generated", "props")


def glb_info(path):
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
        bytes=length,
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
        category = "Characters"
    elif top == "equipment":
        category = "Equipment"
    elif re.search(r"birch|pine|terrain|tree|forest", stem, re.I):
        category = "Environments"
    elif re.search(r"shirt|trousers|armor|armour|vest|helmet", stem, re.I):
        category = "Equipment"
    elif re.search(r"human|male|female|ranger|villager|dwarf|bald|character", stem, re.I):
        category = "Characters"
    else:
        category = "Props"
    return name, category


SCHEMA = """
CREATE TABLE IF NOT EXISTS assets (
 id TEXT PRIMARY KEY, name TEXT NOT NULL, category TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS versions (
 id TEXT PRIMARY KEY, asset TEXT NOT NULL REFERENCES assets(id), number INTEGER NOT NULL,
 path TEXT NOT NULL UNIQUE, created REAL NOT NULL, stamp INTEGER NOT NULL,
 info TEXT NOT NULL, present INTEGER NOT NULL DEFAULT 1, thumbnail TEXT NOT NULL DEFAULT 'pending',
 source_job TEXT, UNIQUE(asset,number)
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
        path = (self.root / relative).resolve()
        if not path.is_relative_to(self.root):
            raise ValueError("Path outside workspace")
        return path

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
                    key = hashlib.sha256(str(rel).encode()).hexdigest()[:24]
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
            rows = db.execute("""SELECT a.name,a.category,v.*,json_extract(j.params,'$.body_mask') AS masked
                               FROM assets a JOIN library_versions v ON v.asset=a.id LEFT JOIN jobs j ON j.id=v.source_job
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
